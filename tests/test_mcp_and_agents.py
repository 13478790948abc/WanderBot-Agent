#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试脚本：MCP 工具层 → A2A 代理层 → 主 API 全链路 端到端测试

三层覆盖：
  第一层 MCP 直连（不经 LLM）：验证三个 MCP Server 的所有查询工具 + 模拟预订工具
    - 8001 TicketTools: query_train / query_flight / query_concert / order_train
    - 8002 WeatherTools: query_weather
    - 8003 TripTools:   query_car_rental / query_tour_group / query_insurance
  第二层 A2A 代理（自然语言 → LLM → MCP）：验证三个子代理能正确提取参数并返回结果
    - 5005 WeatherQueryAssistant / 5006 TicketAssistant / 5007 TripAssistant
  第三层 主 API 全链路（前端接口 → 主助手 → A2A → MCP）：
    - 注册/登录 → 创建会话 → 流式对话 → 校验回复 → 清理

用法：
    python tests/test_mcp_and_agents.py [API_BASE_URL]
    默认 API_BASE_URL = http://127.0.0.1:8080
"""
import asyncio
import json
import socket
import sys
import time
import uuid

import requests

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

API_BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
SUFFIX = uuid.uuid4().hex[:8]
TODAY = time.strftime("%Y-%m-%d")
DATA_DATE = "2026-08-01"  # 数据库中票务/租车测试数据的日期

passed = 0
failed = 0


def check(name, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name} {detail}")


def wait_port(host, port, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=2):
                return True
        except OSError:
            time.sleep(1)
    return False


# ==================== 第一层：MCP 直连 ====================

def mcp_call(port, tool, arguments):
    """JSON-RPC 调用 MCP 工具，返回 (结果文本, 是否协议级成功)"""
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": tool, "arguments": arguments}}
    r = requests.post(f"http://127.0.0.1:{port}/", json=payload, timeout=90)
    body = r.json()
    if body.get("error"):
        return str(body["error"]), False
    content = (body.get("result") or {}).get("content", [])
    text = content[0]["text"] if content else ""
    return text, True


def mcp_data(port, tool, arguments):
    """调用工具并解析业务 JSON，返回 dict"""
    text, ok = mcp_call(port, tool, arguments)
    if not ok:
        return {"status": "rpc_error", "message": text}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"status": "raw", "message": text}


def test_mcp_layer():
    print("=== 第一层：MCP 工具直连测试 ===")
    for port in (8001, 8002, 8003):
        if not wait_port("127.0.0.1", port):
            check(f"MCP {port} 在线", False, "端口未监听")
            return
        tools = requests.get(f"http://127.0.0.1:{port}/tools", timeout=10).json()
        check(f"MCP {port} 在线 ({len(tools)}个工具)", len(tools) > 0)

    # 天气
    r = mcp_data(8002, "query_weather", {"city": "北京", "start_date": TODAY, "end_date": TODAY})
    check("天气: 北京今天 query_weather", r.get("status") == "success" and len(r.get("data", [])) > 0, str(r)[:200])

    # 票务
    r = mcp_data(8001, "query_train", {"departure_city": "北京", "arrival_city": "成都", "date": DATA_DATE})
    check("火车票: 北京→成都 query_train", r.get("status") == "success" and any("G351" in str(x) for x in r.get("data", [])), str(r)[:200])
    r = mcp_data(8001, "query_train", {"departure_city": "北京", "arrival_city": "成都", "date": DATA_DATE, "seat_type": None})
    check("火车票: 可选参数传null不报错", r.get("status") == "success", str(r)[:200])
    r = mcp_data(8001, "query_flight", {"departure_city": "北京", "arrival_city": "成都", "date": DATA_DATE})
    check("机票: 北京→成都 query_flight", r.get("status") == "success" and any("CA4116" in str(x) for x in r.get("data", [])), str(r)[:200])
    r = mcp_data(8001, "query_concert", {"artist": "薛之谦", "city": "成都"})
    check("演唱会: 薛之谦成都 query_concert", r.get("status") == "success" and len(r.get("data", [])) > 0, str(r)[:200])
    text, ok = mcp_call(8001, "order_train", {"departure_date": DATA_DATE, "train_number": "G351", "seat_type": "二等座", "number": 1})
    check("模拟预订: order_train", ok and "预定成功" in text, text[:200])

    # 行程
    r = mcp_data(8003, "query_car_rental", {"pickup_city": "成都", "return_city": "成都", "date": DATA_DATE})
    check("租车: 成都 query_car_rental", r.get("status") == "success" and len(r.get("data", [])) > 0, str(r)[:200])
    r = mcp_data(8003, "query_insurance", {})
    check("保险: query_insurance", r.get("status") == "success" and len(r.get("data", [])) > 0, str(r)[:200])
    r = mcp_data(8003, "query_tour_group", {"query_text": "想看雪山的地方"})
    check("旅游团: Milvus语义搜索 query_tour_group", r.get("status") == "success" and len(r.get("data", [])) > 0, str(r)[:300])


# ==================== 第二层：A2A 代理 ====================

def a2a_query(port, text):
    from python_a2a import A2AClient, TextContent, Message, MessageRole, Task
    client = A2AClient(f"http://127.0.0.1:{port}", timeout=180)
    msg = Message(content=TextContent(text=text), role=MessageRole.USER)
    task = Task(id="task-" + str(uuid.uuid4()), message=msg.to_dict())
    resp = asyncio.run(client.send_task_async(task))
    state = str(resp.status.state)
    if resp.artifacts:
        return state, resp.artifacts[0]["parts"][0]["text"]
    if resp.status.message:
        content = resp.status.message.get("content", {})
        return state, content.get("text", str(resp.status.message)) if isinstance(content, dict) else str(content)
    return state, ""


def test_a2a_layer():
    print("=== 第二层：A2A 代理自然语言测试 ===")
    for port in (5005, 5006, 5007):
        if not wait_port("127.0.0.1", port):
            check(f"A2A {port} 在线", False, "端口未监听")
            return

    state, text = a2a_query(5005, "北京今天天气怎么样？")
    check("天气代理: 北京今天天气", "COMPLETED" in state and "北京" in text and ("℃" in text or "度" in text or "气温" in text), f"[{state}] {text[:200]}")

    state, text = a2a_query(5006, f"查询{DATA_DATE}北京到成都的火车票")
    check("票务代理: 火车票查询", "COMPLETED" in state and ("G351" in text or "车次" in text), f"[{state}] {text[:200]}")

    state, text = a2a_query(5006, "查询薛之谦在成都的演唱会门票")
    check("票务代理: 演唱会查询", "COMPLETED" in state and "薛之谦" in text, f"[{state}] {text[:200]}")

    state, text = a2a_query(5007, f"我想{DATA_DATE}在成都租一辆经济型汽车")
    check("行程代理: 租车查询", "COMPLETED" in state and ("租车" in text or "经济型" in text or "卡罗拉" in text or "朗逸" in text), f"[{state}] {text[:200]}")

    state, text = a2a_query(5007, "推荐一些可以看雪山的旅游团")
    check("行程代理: 旅游团语义搜索", "COMPLETED" in state and len(text) > 20, f"[{state}] {text[:200]}")

    state, text = a2a_query(5007, "有哪些旅行保险产品？")
    check("行程代理: 保险查询", "COMPLETED" in state and "保险" in text, f"[{state}] {text[:200]}")


# ==================== 第三层：主 API 全链路 ====================

def send_stream(token, conv_id, message):
    resp = requests.post(f"{API_BASE}/api/chat/stream",
                         headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                         json={"message": message, "conversation_id": conv_id},
                         stream=True, timeout=300)
    if resp.status_code != 200:
        return "", False
    full, done = "", False
    for line in resp.iter_lines():
        if not line:
            continue
        text = line.decode("utf-8")
        if text == "data: [DONE]":
            done = True
        elif text.startswith("data: "):
            try:
                full += json.loads(text[6:]).get("chunk", "")
            except json.JSONDecodeError:
                pass
    return full, done


def test_full_chain():
    print("=== 第三层：主 API 全链路测试 ===")
    resp = requests.post(f"{API_BASE}/api/auth/register", json={
        "username": f"e2e_{SUFFIX}", "password": "test1234", "nickname": "全链路测试"
    }, timeout=10)
    if resp.status_code != 200:
        check("注册测试用户", False, resp.text[:200])
        return None
    token = resp.json()["data"]["token"]
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    conv_id = requests.post(f"{API_BASE}/api/conversations", headers=headers, timeout=10).json()["data"]["id"]

    reply, done = send_stream(token, conv_id, "北京今天天气怎么样？")
    check("全链路: 天气查询", done and "北京" in reply and "失败" not in reply and "不可用" not in reply, reply[:250])

    reply, done = send_stream(token, conv_id, f"查询{DATA_DATE}北京到成都的高铁票，二等座")
    check("全链路: 火车票查询", done and ("G351" in reply or "二等座" in reply) and "不可用" not in reply, reply[:250])

    reply, done = send_stream(token, conv_id, "有哪些旅行保险可以买？")
    check("全链路: 保险查询", done and "保险" in reply and "不可用" not in reply, reply[:250])

    # 清理：删除会话（消息级联删除）
    requests.delete(f"{API_BASE}/api/conversations/{conv_id}", headers=headers, timeout=10)
    return token


def cleanup_user(token):
    """从数据库删除测试用户及其记忆数据（会话已通过API删除）"""
    if not token:
        return
    import os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import mysql.connector
    from config import Config
    import jwt as pyjwt
    # 与 api_server 一致的密钥
    secret = "wanderbot_jwt_secret_key_2026_secure"
    try:
        uid = pyjwt.decode(token, secret, algorithms=["HS256"])["user_id"]
    except Exception:
        return
    c = Config()
    conn = mysql.connector.connect(host=c.host, user=c.user, password=c.password, database=c.database)
    cur = conn.cursor()
    for t in ("short_term_messages", "query_history", "user_profiles"):
        cur.execute(f"DELETE FROM {t} WHERE user_id = %s", (uid,))
    cur.execute("DELETE FROM users WHERE id = %s", (uid,))
    conn.commit()
    conn.close()
    print(f"  [清理] 测试用户 {uid} 及其数据已删除")


def main():
    test_mcp_layer()
    test_a2a_layer()
    token = test_full_chain()
    cleanup_user(token)
    print(f"\n结果: {passed} 通过, {failed} 失败")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
