#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试脚本：验证用户认证和对话管理功能
"""

import requests
import json
import sys

BASE_URL = "http://127.0.0.1:8080"

def test_register():
    """测试用户注册"""
    print("\n=== 测试1: 用户注册 ===")
    url = f"{BASE_URL}/api/auth/register"
    data = {
        "username": "testuser",
        "password": "testpass123",
        "nickname": "测试用户"
    }

    try:
        response = requests.post(url, json=data, timeout=10)
        print(f"状态码: {response.status_code}")
        result = response.json()
        print(f"响应: {json.dumps(result, indent=2, ensure_ascii=False)}")

        if response.status_code == 200 and result.get("status") == "success":
            print("✓ 注册成功")
            return result.get("data", {}).get("token")
        else:
            print("✗ 注册失败")
            return None
    except Exception as e:
        print(f"✗ 请求失败: {e}")
        return None

def test_login():
    """测试用户登录"""
    print("\n=== 测试2: 用户登录 ===")
    url = f"{BASE_URL}/api/auth/login"
    data = {
        "username": "testuser",
        "password": "testpass123"
    }

    try:
        response = requests.post(url, json=data, timeout=10)
        print(f"状态码: {response.status_code}")
        result = response.json()
        print(f"响应: {json.dumps(result, indent=2, ensure_ascii=False)}")

        if response.status_code == 200 and result.get("status") == "success":
            print("✓ 登录成功")
            return result.get("data", {}).get("token")
        else:
            print("✗ 登录失败")
            return None
    except Exception as e:
        print(f"✗ 请求失败: {e}")
        return None

def test_get_user_info(token):
    """测试获取用户信息"""
    print("\n=== 测试3: 获取用户信息 ===")
    url = f"{BASE_URL}/api/auth/me"
    headers = {"Authorization": f"Bearer {token}"}

    try:
        response = requests.get(url, headers=headers, timeout=10)
        print(f"状态码: {response.status_code}")
        result = response.json()
        print(f"响应: {json.dumps(result, indent=2, ensure_ascii=False)}")

        if response.status_code == 200 and result.get("status") == "success":
            print("✓ 获取用户信息成功")
            return True
        else:
            print("✗ 获取用户信息失败")
            return False
    except Exception as e:
        print(f"✗ 请求失败: {e}")
        return False

def test_list_conversations(token):
    """测试获取对话列表"""
    print("\n=== 测试4: 获取对话列表 ===")
    url = f"{BASE_URL}/api/conversations"
    headers = {"Authorization": f"Bearer {token}"}

    try:
        response = requests.get(url, headers=headers, timeout=10)
        print(f"状态码: {response.status_code}")
        result = response.json()
        print(f"响应: {json.dumps(result, indent=2, ensure_ascii=False)}")

        if response.status_code == 200 and result.get("status") == "success":
            print("✓ 获取对话列表成功")
            return result.get("data", [])
        else:
            print("✗ 获取对话列表失败")
            return []
    except Exception as e:
        print(f"✗ 请求失败: {e}")
        return []

def test_create_conversation(token):
    """测试创建对话"""
    print("\n=== 测试5: 创建新对话 ===")
    url = f"{BASE_URL}/api/conversations"
    headers = {"Authorization": f"Bearer {token}"}

    try:
        response = requests.post(url, headers=headers, timeout=10)
        print(f"状态码: {response.status_code}")
        result = response.json()
        print(f"响应: {json.dumps(result, indent=2, ensure_ascii=False)}")

        if response.status_code == 200 and result.get("status") == "success":
            print("✓ 创建对话成功")
            return result.get("data", {}).get("id")
        else:
            print("✗ 创建对话失败")
            return None
    except Exception as e:
        print(f"✗ 请求失败: {e}")
        return None

def test_chat_stream(token, conversation_id):
    """测试流式对话（演唱会门票预订）"""
    print("\n=== 测试6: 流式对话（演唱会门票预订）===")
    url = f"{BASE_URL}/api/chat/stream"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    data = {
        "message": "帮我预定北京到成都的高铁票，二等座就行，顺便帮我预定薛之谦的演唱会，帮我规划行程。",
        "conversation_id": conversation_id
    }

    try:
        response = requests.post(url, json=data, headers=headers, stream=True, timeout=120)
        print(f"状态码: {response.status_code}")

        if response.status_code == 200:
            print("✓ 流式对话开始")
            print("响应内容:")
            full_response = ""
            for line in response.iter_lines():
                if line:
                    line_str = line.decode('utf-8')
                    if line_str.startswith('data: '):
                        content = line_str[6:]
                        if content == '[DONE]':
                            print("\n✓ 流式对话完成")
                            break
                        try:
                            data = json.loads(content)
                            if 'chunk' in data:
                                chunk = data['chunk']
                                full_response += chunk
                                print(chunk, end='', flush=True)
                            elif 'title_update' in data:
                                print(f"\n[标题更新: {data['title_update']}]")
                        except json.JSONDecodeError:
                            pass

            print(f"\n\n完整响应长度: {len(full_response)} 字符")
            return full_response
        else:
            print(f"✗ 流式对话失败: {response.status_code}")
            return None
    except Exception as e:
        print(f"✗ 请求失败: {e}")
        return None

def test_get_conversation_messages(token, conversation_id):
    """测试获取对话消息"""
    print(f"\n=== 测试7: 获取对话 {conversation_id} 的消息 ===")
    url = f"{BASE_URL}/api/conversations/{conversation_id}/messages"
    headers = {"Authorization": f"Bearer {token}"}

    try:
        response = requests.get(url, headers=headers, timeout=10)
        print(f"状态码: {response.status_code}")
        result = response.json()

        if response.status_code == 200 and result.get("status") == "success":
            messages = result.get("data", [])
            print(f"✓ 获取消息成功，共 {len(messages)} 条消息")
            for i, msg in enumerate(messages, 1):
                role = msg.get("role", "unknown")
                content = msg.get("content", "")[:100]
                print(f"  {i}. [{role}]: {content}...")
            return messages
        else:
            print("✗ 获取消息失败")
            return []
    except Exception as e:
        print(f"✗ 请求失败: {e}")
        return []

def main():
    """主测试流程"""
    print("=" * 60)
    print("WanderBot 用户认证和对话管理测试")
    print("=" * 60)

    # 测试1: 注册
    token = test_register()
    if not token:
        print("\n注册失败，尝试登录...")
        token = test_login()

    if not token:
        print("\n✗ 无法获取有效的 token，测试终止")
        sys.exit(1)

    # 测试2: 登录
    if not token:
        token = test_login()

    # 测试3: 获取用户信息
    test_get_user_info(token)

    # 测试4: 获取对话列表
    conversations = test_list_conversations(token)

    # 测试5: 创建对话
    conversation_id = test_create_conversation(token)

    if not conversation_id:
        print("\n✗ 无法创建对话，测试终止")
        sys.exit(1)

    # 测试6: 流式对话（演唱会门票预订）
    response = test_chat_stream(token, conversation_id)

    if response:
        print("\n\n=== 检查响应内容 ===")
        # 检查是否包含火车票预订成功信息
        if "火车票" in response or "高铁" in response:
            print("✓ 响应包含火车票/高铁信息")
        else:
            print("✗ 响应缺少火车票/高铁信息")

        # 检查是否包含演唱会门票预订成功信息
        if "演唱会" in response or "薛之谦" in response:
            print("✓ 响应包含演唱会信息")
        else:
            print("✗ 响应缺少演唱会信息")

        # 检查是否调用了预订工具
        if "预定成功" in response or "预订成功" in response or "已锁定" in response:
            print("✓ 响应包含预订成功信息")
        else:
            print("✗ 响应缺少预订成功信息（可能没有调用 order 工具）")

    # 测试7: 获取对话消息
    messages = test_get_conversation_messages(token, conversation_id)

    print("\n" + "=" * 60)
    print("测试完成")
    print("=" * 60)

if __name__ == "__main__":
    main()
