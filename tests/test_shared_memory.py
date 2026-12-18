#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试脚本：验证全局共享记忆功能

覆盖场景：
1. 载荷解析：新版 JSON 载荷 / 旧版纯文本 / 非法 JSON 的兼容
2. 客户端降级：记忆服务不可用时返回空结果，不抛异常
3. 记忆工具安全：LangChain 工具 Schema 不暴露 user_id（服务端绑定）
4. MCP 工具发现：8004 端口提供 5 个记忆工具
5. 保存与语义检索：写入后能检索到
6. 用户隔离：用户B检索不到用户A的记忆
7. 语义去重：重复保存相似记忆返回 duplicate
8. 删除归属校验：用户B无法删除用户A的记忆（not_found）
9. 清空：clear 后本人记忆为空

用法：
    先启动记忆服务：python mcp_server/mcp_memory_server.py
    python tests/test_shared_memory.py [MCP_URL]
    默认 MCP_URL = http://127.0.0.1:8004
    （记忆服务未启动时，集成部分自动跳过，仅运行单元测试）
"""
import json
import os
import random
import sys

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared_memory import SharedMemoryClient, parse_agent_payload, create_memory_tools

MCP_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8004"

passed = 0
failed = 0
skipped = 0


def check(name, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name} {detail}")


def skip(name, reason):
    global skipped
    skipped += 1
    print(f"  [SKIP] {name} ({reason})")


def call_tool(name, arguments):
    """直接通过 JSON-RPC 调用记忆 MCP 工具，返回解析后的 dict"""
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": name, "arguments": arguments}}
    r = requests.post(MCP_URL, json=payload,
                      headers={"Content-Type": "application/json; charset=utf-8"}, timeout=60)
    result = r.json()
    content = result.get("result", {}).get("content", [])
    return json.loads(content[0]["text"]) if content else {"status": "error", "raw": result}


def server_online():
    try:
        requests.get(f"{MCP_URL}/tools", timeout=3)
        return True
    except requests.RequestException:
        return False


def test_payload_parsing():
    print("=== 测试1: A2A 载荷解析（新旧格式兼容） ===")
    new_payload = {"text": json.dumps({
        "history": "User: 你好", "query": "北京天气", "user_id": 42, "shared_memory": "- 用户偏好靠窗"
    }, ensure_ascii=False)}
    p = parse_agent_payload(new_payload)
    check("新格式解析 query", p["query"] == "北京天气")
    check("新格式解析 user_id", p["user_id"] == 42)
    check("新格式解析 shared_memory", "靠窗" in p["shared_memory"])

    p = parse_agent_payload({"text": "北京明天天气"})
    check("旧格式纯文本作为 query", p["query"] == "北京明天天气")
    check("旧格式 user_id 为 None", p["user_id"] is None)

    p = parse_agent_payload({"text": "{不是合法JSON"})
    check("非法 JSON 降级为纯文本", p["query"] == "{不是合法JSON" and p["user_id"] is None)


def test_client_failsoft():
    print("=== 测试2: 客户端优雅降级（记忆服务不可用） ===")
    client = SharedMemoryClient(user_id=1, mcp_url="http://127.0.0.1:59999")  # 不存在的端口
    check("search 返回空列表", client.search("偏好") == [])
    check("search_text 返回空串", client.search_text("偏好") == "")
    check("save 返回 False", client.save("测试记忆") is False)
    check("list_recent 返回空列表", client.list_recent() == [])


def test_tool_schema_security():
    print("=== 测试3: 记忆工具 Schema 不暴露 user_id ===")
    tools = create_memory_tools(user_id=42, source_agent="TestAgent")
    names = {t.name for t in tools}
    check("提供 recall_memory / remember_fact", names == {"recall_memory", "remember_fact"})
    for t in tools:
        props = t.args_schema.model_json_schema().get("properties", {})
        check(f"{t.name} 参数不含 user_id", "user_id" not in props, f"实际参数: {list(props)}")


def test_integration():
    print("=== 测试4: MCP 工具发现 ===")
    tools_info = requests.get(f"{MCP_URL}/tools", timeout=10).json()
    names = {t["name"] for t in tools_info}
    expected = {"save_memory", "search_memory", "list_memories", "delete_memory", "clear_memories"}
    check("提供 5 个记忆工具", expected <= names, f"实际: {names}")

    uid_a = random.randint(10**9, 2 * 10**9)
    uid_b = uid_a + 1
    client_a = SharedMemoryClient(user_id=uid_a, source_agent="TestAgent", mcp_url=MCP_URL)

    print("=== 测试5: 保存与语义检索 ===")
    ok = client_a.save("用户偏好靠窗座位", "preference")
    check("保存记忆成功", ok)
    results = client_a.search("座位喜好", top_k=3)
    check("语义检索命中", any("靠窗" in m["content"] for m in results), f"结果: {results}")

    print("=== 测试6: 用户隔离 ===")
    client_b = SharedMemoryClient(user_id=uid_b, source_agent="TestAgent", mcp_url=MCP_URL)
    results_b = client_b.search("座位喜好", top_k=3)
    check("用户B检索不到用户A的记忆", not any("靠窗" in m["content"] for m in results_b),
          f"结果: {results_b}")
    list_b = client_b.list_recent()
    check("用户B记忆列表为空", list_b == [], f"结果: {list_b}")

    print("=== 测试7: 语义去重 ===")
    dup = call_tool("save_memory", {"user_id": uid_a, "content": "用户偏好靠窗的座位",
                                    "category": "preference", "source_agent": "TestAgent"})
    check("相似记忆返回 duplicate", dup.get("status") == "duplicate", f"结果: {dup}")

    print("=== 测试8: 删除归属校验 ===")
    memories = client_a.list_recent()
    mid = memories[0]["memory_id"] if memories else ""
    cross = call_tool("delete_memory", {"user_id": uid_b, "memory_id": mid})
    check("用户B删除用户A记忆返回 not_found", cross.get("status") == "not_found", f"结果: {cross}")
    own = call_tool("delete_memory", {"user_id": uid_a, "memory_id": mid})
    check("用户A删除本人记忆成功", own.get("status") == "success", f"结果: {own}")

    print("=== 测试9: 清空记忆 ===")
    client_a.save("用户常从北京出发", "fact")
    cleared = client_a.clear()
    check("清空成功", cleared)
    check("清空后列表为空", client_a.list_recent() == [])


def main():
    test_payload_parsing()
    test_client_failsoft()
    test_tool_schema_security()

    if server_online():
        test_integration()
    else:
        skip("集成测试（测试4-9）", f"记忆服务未启动: {MCP_URL}")

    print(f"\n结果: {passed} 通过, {failed} 失败, {skipped} 跳过")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()