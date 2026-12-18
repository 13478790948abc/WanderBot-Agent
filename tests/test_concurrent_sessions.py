#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试脚本：验证同一用户并发操作多个会话时不会串台

覆盖场景：
1. 同一用户在两个会话同时发起流式请求（不同城市），
   各会话持久化的消息互不混入对方内容
2. 并发结束后，在会话1追问上下文问题，回答应基于会话1的历史（北京），
   而不是会话2的历史（上海）

用法：
    python tests/test_concurrent_sessions.py [BASE_URL]
    默认 BASE_URL = http://127.0.0.1:8080
"""
import json
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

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


def headers(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def send_stream(token, conv_id, message):
    """发送消息并消费完整SSE流，返回 (完整回复, 是否收到DONE)"""
    resp = requests.post(f"{BASE_URL}/api/chat/stream", headers=headers(token),
                         json={"message": message, "conversation_id": conv_id},
                         stream=True, timeout=180)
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


def get_messages(token, conv_id):
    resp = requests.get(f"{BASE_URL}/api/conversations/{conv_id}/messages",
                        headers=headers(token), timeout=10)
    resp.raise_for_status()
    return resp.json()["data"]


def main():
    # 等待服务就绪
    for _ in range(30):
        try:
            requests.get(f"{BASE_URL}/", timeout=2)
            break
        except requests.RequestException:
            time.sleep(1)

    print("=== 准备：注册一个用户，创建两个会话 ===")
    resp = requests.post(f"{BASE_URL}/api/auth/register", json={
        "username": f"conc_{SUFFIX}", "password": "test1234", "nickname": "并发测试"
    }, timeout=10)
    resp.raise_for_status()
    token = resp.json()["data"]["token"]

    conv1 = requests.post(f"{BASE_URL}/api/conversations", headers=headers(token), timeout=10).json()["data"]["id"]
    conv2 = requests.post(f"{BASE_URL}/api/conversations", headers=headers(token), timeout=10).json()["data"]["id"]

    print("=== 测试1: 两个会话同时发送不同城市的请求 ===")
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(send_stream, token, conv1, "我想去北京旅游，帮我查一下天气")
        f2 = pool.submit(send_stream, token, conv2, "我想去上海旅游，帮我查一下天气")
        reply1, done1 = f1.result()
        reply2, done2 = f2.result()

    check("会话1流正常结束", done1)
    check("会话2流正常结束", done2)

    msgs1 = get_messages(token, conv1)
    msgs2 = get_messages(token, conv2)
    text1 = "\n".join(m["content"] for m in msgs1)
    text2 = "\n".join(m["content"] for m in msgs2)

    check("会话1包含北京", "北京" in text1)
    check("会话1不混入上海", "上海" not in text1, f"会话1内容: {text1[:200]}")
    check("会话2包含上海", "上海" in text2)
    check("会话2不混入北京", "北京" not in text2, f"会话2内容: {text2[:200]}")
    check("会话1消息数=2(user+assistant)", len(msgs1) == 2, f"实际 {len(msgs1)}")
    check("会话2消息数=2(user+assistant)", len(msgs2) == 2, f"实际 {len(msgs2)}")

    print("=== 测试2: 并发后追问上下文，验证记忆归属 ===")
    # 不直接点名城市：意图识别必须从会话1的历史中解析出"北京"。
    # 若上下文串到会话2，改写后的查询会变成"上海明天天气"。
    reply, done = send_stream(token, conv1, "我刚才说的那个城市明天天气怎么样？")
    check("追问流正常结束", done)
    check("回答基于会话1的上下文(北京)", "北京" in reply, f"实际回复: {reply[:200]}")
    check("回答未被会话2污染(上海)", "上海" not in reply, f"实际回复: {reply[:200]}")

    print("=== 清理：删除测试会话 ===")
    for cid in (conv1, conv2):
        requests.delete(f"{BASE_URL}/api/conversations/{cid}", headers=headers(token), timeout=10)

    print(f"\n结果: {passed} 通过, {failed} 失败")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
