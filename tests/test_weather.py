#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
天气服务测试脚本
测试 MCP Server (端口 8002) 和 A2A Agent Server (端口 5005)
"""

import requests
import json
import time
from datetime import datetime, timedelta

# 服务地址
MCP_SERVER_URL = "http://127.0.0.1:8002"
AGENT_SERVER_URL = "http://127.0.0.1:5005"


def print_separator(title):
    """打印分隔线"""
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}\n")


def test_mcp_server_health():
    """测试1: MCP Server 健康检查"""
    print_separator("测试1: MCP Server 健康检查")

    try:
        # 获取可用工具列表
        resp = requests.get(f"{MCP_SERVER_URL}/tools", timeout=5)
        print(f"状态码: {resp.status_code}")

        if resp.status_code == 200:
            tools = resp.json()
            print(f"可用工具数量: {len(tools)}")
            for tool in tools:
                print(f"  - {tool['name']}: {tool.get('description', 'N/A')[:50]}...")
            print("✅ MCP Server 运行正常")
            return True
        else:
            print(f"❌ MCP Server 返回异常: {resp.text}")
            return False
    except Exception as e:
        print(f"❌ 连接 MCP Server 失败: {e}")
        return False


def test_mcp_query_weather(city, start_date, end_date):
    """测试2: 直接调用 MCP Server 查询天气"""
    print_separator(f"测试2: MCP 直接查询 - {city} ({start_date} ~ {end_date})")

    try:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "query_weather",
                "arguments": {
                    "city": city,
                    "start_date": start_date,
                    "end_date": end_date
                }
            }
        }

        resp = requests.post(
            MCP_SERVER_URL,
            json=payload,
            headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=30
        )

        print(f"状态码: {resp.status_code}")
        result = resp.json()

        if "result" in result:
            content = result["result"].get("content", [])
            if content and "text" in content[0]:
                weather_data = json.loads(content[0]["text"])
                print(f"查询状态: {weather_data.get('status')}")

                if weather_data.get("status") == "success":
                    data = weather_data.get("data", [])
                    print(f"返回数据条数: {len(data)}")
                    if data:
                        print(f"第一条记录: {json.dumps(data[0], ensure_ascii=False, indent=2)}")
                    print("✅ MCP 查询成功")
                    return True
                else:
                    print(f"消息: {weather_data.get('message')}")
                    print("⚠️  MCP 查询无数据")
                    return True
        elif "error" in result:
            print(f"错误: {result['error']}")
            print("❌ MCP 查询失败")
            return False

    except Exception as e:
        print(f"❌ MCP 查询异常: {e}")
        return False


def test_agent_server_health():
    """测试3: A2A Agent Server 健康检查"""
    print_separator("测试3: A2A Agent Server 健康检查")

    try:
        # 获取 Agent Card
        resp = requests.get(f"{AGENT_SERVER_URL}/.well-known/agent.json", timeout=5)
        print(f"状态码: {resp.status_code}")

        if resp.status_code == 200:
            agent_card = resp.json()
            print(f"Agent 名称: {agent_card.get('name')}")
            print(f"Agent 描述: {agent_card.get('description')}")
            print(f"Agent 版本: {agent_card.get('version')}")
            print(f"技能列表:")
            for skill in agent_card.get("skills", []):
                print(f"  - {skill['name']}: {skill.get('description', 'N/A')[:50]}...")
            print("✅ Agent Server 运行正常")
            return True
        else:
            print(f"❌ Agent Server 返回异常: {resp.text}")
            return False
    except Exception as e:
        print(f"❌ 连接 Agent Server 失败: {e}")
        return False


def test_agent_query(query_text):
    """测试4: 通过 A2A Agent 查询天气"""
    print_separator(f"测试4: Agent 查询 - {query_text}")

    try:
        # 构造 A2A 任务请求
        task = {
            "id": f"test-{int(time.time())}",
            "sessionId": f"session-{int(time.time())}",
            "message": {
                "role": "user",
                "content": {
                    "type": "text",
                    "text": query_text
                }
            }
        }

        print(f"发送任务: {json.dumps(task, ensure_ascii=False)}")
        print("等待 Agent 处理...")

        start_time = time.time()
        resp = requests.post(
            f"{AGENT_SERVER_URL}/tasks/send",
            json=task,
            headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=60
        )
        elapsed = time.time() - start_time

        print(f"状态码: {resp.status_code}")
        print(f"响应时间: {elapsed:.2f}s")

        if resp.status_code == 200:
            result = resp.json()
            status = result.get("status", {})
            state = status.get("state")

            print(f"任务状态: {state}")

            if state == "completed":
                artifacts = result.get("artifacts", [])
                if artifacts:
                    parts = artifacts[0].get("parts", [])
                    if parts and parts[0].get("type") == "text":
                        answer = parts[0]["text"]
                        print(f"\nAgent 回答:\n{answer}")
                print("✅ Agent 查询成功")
                return True

            elif state == "failed":
                error_msg = status.get("message", {}).get("content", {}).get("text", "未知错误")
                print(f"错误信息: {error_msg}")
                print("❌ Agent 查询失败")
                return False

            elif state == "input_required":
                question = status.get("message", {}).get("content", {}).get("text", "")
                print(f"Agent 追问: {question}")
                print("⚠️  Agent 需要更多信息")
                return True

            else:
                print(f"未知状态: {state}")
                print(f"完整响应: {json.dumps(result, ensure_ascii=False, indent=2)}")
                return False
        else:
            print(f"❌ Agent Server 返回异常: {resp.text}")
            return False

    except requests.exceptions.Timeout:
        print("❌ 请求超时 (60s)")
        return False
    except Exception as e:
        print(f"❌ Agent 查询异常: {e}")
        return False


def main():
    """主测试流程"""
    print("\n" + "="*60)
    print("  天气服务测试脚本")
    print(f"  测试时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("="*60)

    # 计算测试日期
    today = datetime.now()
    tomorrow = today + timedelta(days=1)
    day_after = today + timedelta(days=2)

    today_str = today.strftime('%Y-%m-%d')
    tomorrow_str = tomorrow.strftime('%Y-%m-%d')
    day_after_str = day_after.strftime('%Y-%m-%d')

    results = []

    # 测试1: MCP Server 健康检查
    results.append(("MCP Server 健康检查", test_mcp_server_health()))

    # 测试2: MCP 直接查询
    results.append(("MCP 直接查询 (成都)", test_mcp_query_weather("成都", tomorrow_str, day_after_str)))

    # 测试3: Agent Server 健康检查
    results.append(("Agent Server 健康检查", test_agent_server_health()))

    # 测试4: Agent 查询 - 明确日期
    results.append(("Agent 查询 (北京明天)", test_agent_query(f"北京{tomorrow_str}天气怎么样？")))

    # 测试5: Agent 查询 - 相对时间
    results.append(("Agent 查询 (上海后天)", test_agent_query("上海后天天气如何？")))

    # 测试6: Agent 查询 - 自然语言
    results.append(("Agent 查询 (广州未来三天)", test_agent_query("广州未来三天的天气预报")))

    # 打印测试结果汇总
    print_separator("测试结果汇总")
    passed = 0
    failed = 0

    for test_name, result in results:
        status = "✅ 通过" if result else "❌ 失败"
        print(f"{status}  {test_name}")
        if result:
            passed += 1
        else:
            failed += 1

    print(f"\n总计: {len(results)} 个测试")
    print(f"通过: {passed} 个")
    print(f"失败: {failed} 个")

    if failed == 0:
        print("\n🎉 所有测试通过！")
    else:
        print(f"\n⚠️  有 {failed} 个测试失败，请检查日志")


if __name__ == "__main__":
    main()
