#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试脚本：验证多用户数据隔离与会话删除功能

覆盖场景：
1. 两个用户各自只能看到自己的会话列表
2. 用户B无法读取/删除/写入用户A的会话（越权返回404）
3. 用户偏好（记忆）按用户隔离
4. 删除会话后，会话及其消息从数据库消失
5. 流式对话接口正常工作（SSE 无服务端错误）

用法：
    python tests/test_user_isolation.py [BASE_URL]
    默认 BASE_URL = http://127.0.0.1:8080
"""
import sys
import time
import uuid

import requests

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
SUFFIX = uuid.uuid4().hex[:8]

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


def register(username):
    resp = requests.post(f"{BASE_URL}/api/auth/register", json={
        "username": username, "password": "test1234", "nickname": username
    }, timeout=10)
    resp.raise_for_status()
    return resp.json()["data"]["token"]


def headers(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def wait_server():
    for _ in range(30):
        try:
            requests.get(f"{BASE_URL}/", timeout=2)
            return True
        except requests.RequestException:
            time.sleep(1)
    return False


def main():
    if not wait_server():
        print("服务器未启动")
        sys.exit(1)

    print("=== 准备：注册两个独立用户 ===")
    token_a = register(f"iso_a_{SUFFIX}")
    token_b = register(f"iso_b_{SUFFIX}")

    print("=== 测试1: 会话列表按用户隔离 ===")
    conv_a = requests.post(f"{BASE_URL}/api/conversations", headers=headers(token_a), timeout=10).json()["data"]
    requests.post(f"{BASE_URL}/api/conversations", headers=headers(token_b), timeout=10)

    list_a = requests.get(f"{BASE_URL}/api/conversations", headers=headers(token_a), timeout=10).json()["data"]
    list_b = requests.get(f"{BASE_URL}/api/conversations", headers=headers(token_b), timeout=10).json()["data"]
    ids_a = {c["id"] for c in list_a}
    ids_b = {c["id"] for c in list_b}
    check("用户A能看到自己的会话", conv_a["id"] in ids_a)
    check("用户B看不到用户A的会话", not (ids_a & ids_b), f"交集: {ids_a & ids_b}")

    print("=== 测试2: 越权访问他人会话返回404 ===")
    resp = requests.get(f"{BASE_URL}/api/conversations/{conv_a['id']}/messages", headers=headers(token_b), timeout=10)
    check("B读取A的会话消息 → 404", resp.status_code == 404, f"实际 {resp.status_code}")
    resp = requests.delete(f"{BASE_URL}/api/conversations/{conv_a['id']}", headers=headers(token_b), timeout=10)
    check("B删除A的会话 → 404", resp.status_code == 404, f"实际 {resp.status_code}")
    resp = requests.post(f"{BASE_URL}/api/chat/stream", headers=headers(token_b),
                         json={"message": "你好", "conversation_id": conv_a["id"]}, timeout=30)
    check("B向A的会话发消息 → 404", resp.status_code == 404, f"实际 {resp.status_code}")

    print("=== 测试3: 记忆（用户偏好）按用户隔离 ===")
    requests.post(f"{BASE_URL}/api/memory/profile", headers=headers(token_a),
                  json={"profile": {"座位喜好": "二等座"}}, timeout=30)
    mem_a = requests.get(f"{BASE_URL}/api/memory", headers=headers(token_a), timeout=30).json()["data"]
    mem_b = requests.get(f"{BASE_URL}/api/memory", headers=headers(token_b), timeout=30).json()["data"]
    check("A的偏好已保存", mem_a["user_profile"].get("座位喜好") == "二等座")
    check("B看不到A的偏好", "座位喜好" not in mem_b["user_profile"], f"B的偏好: {mem_b['user_profile']}")

    print("=== 测试4: 流式对话 + 按会话加载历史 ===")
    resp = requests.post(f"{BASE_URL}/api/chat/stream", headers=headers(token_a),
                         json={"message": "你好", "conversation_id": conv_a["id"]},
                         stream=True, timeout=120)
    check("A发送消息 → 200", resp.status_code == 200, f"实际 {resp.status_code}")
    full = ""
    got_done = False
    for line in resp.iter_lines():
        if not line:
            continue
        text = line.decode("utf-8")
        if text == "data: [DONE]":
            got_done = True
        elif text.startswith("data: "):
            import json
            try:
                payload = json.loads(text[6:])
                full += payload.get("chunk", "")
            except json.JSONDecodeError:
                pass
    check("SSE 正常结束([DONE])", got_done)
    check("收到非空回复", len(full) > 0, f"回复长度 {len(full)}")

    msgs = requests.get(f"{BASE_URL}/api/conversations/{conv_a['id']}/messages",
                        headers=headers(token_a), timeout=10).json()["data"]
    check("消息已持久化(user+assistant)", len(msgs) >= 2, f"实际 {len(msgs)} 条")

    print("=== 测试5: 删除会话（消息一并删除） ===")
    resp = requests.delete(f"{BASE_URL}/api/conversations/{conv_a['id']}", headers=headers(token_a), timeout=10)
    check("A删除自己的会话 → 200", resp.status_code == 200, f"实际 {resp.status_code}")
    list_a = requests.get(f"{BASE_URL}/api/conversations", headers=headers(token_a), timeout=10).json()["data"]
    check("会话列表中已消失", conv_a["id"] not in {c["id"] for c in list_a})
    resp = requests.get(f"{BASE_URL}/api/conversations/{conv_a['id']}/messages", headers=headers(token_a), timeout=10)
    check("消息接口返回404", resp.status_code == 404)

    print(f"\n结果: {passed} 通过, {failed} 失败")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
