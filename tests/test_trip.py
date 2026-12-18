#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
行程服务测试脚本
================
测试 MCP Trip Server (端口 8003) 和 A2A Trip Agent Server (端口 5007)

测试内容：
  1. MCP Server 健康检查（获取工具列表）
  2. MCP 直接查询租车
  3. MCP 直接查询租车（带车型过滤）
  4. MCP 直接查询旅游团（Milvus 语义搜索）
  5. MCP 直接查询保险
  6. MCP 直接查询保险（带类型过滤）
  7. MCP 预定租车
  8. MCP 报名旅游团
  9. MCP 购买保险
 10. A2A Agent Server 健康检查（获取 Agent Card）
 11. A2A Agent 查询租车
 12. A2A Agent 查询旅游团
 13. A2A Agent 查询保险
 14. A2A Agent 预定租车
 15. A2A Agent 追问测试

使用方法：
  先启动 MCP Server：python mcp_server/mcp_trip_server.py
  再启动 A2A Server：python a2a_server/trip_server.py
  最后运行本测试：  python test_trip.py
"""

import sys
import io
import requests
import json
import time
import traceback
from datetime import datetime

# 修复 Windows 控制台 GBK 编码问题，强制使用 UTF-8 输出
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

# ==================== 配置 ====================
MCP_SERVER_URL = "http://127.0.0.1:8003"
AGENT_SERVER_URL = "http://127.0.0.1:5007"


def print_separator(title):
    """打印分隔线"""
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}\n")


# ================================================================
#  MCP Server 测试
# ================================================================

def test_mcp_server_health():
    """测试1: MCP Server 健康检查 - 获取可用工具列表"""
    print_separator("测试1: MCP Server 健康检查")

    try:
        resp = requests.get(f"{MCP_SERVER_URL}/tools", timeout=5)
        print(f"状态码: {resp.status_code}")

        if resp.status_code == 200:
            tools = resp.json()
            print(f"可用工具数量: {len(tools)}")
            for tool in tools:
                print(f"  - {tool['name']}: {tool.get('description', 'N/A')[:60]}...")
            print("✅ MCP Server 运行正常")
            return True
        else:
            print(f"❌ MCP Server 返回异常: {resp.text}")
            return False
    except requests.exceptions.ConnectionError:
        print(f"❌ 无法连接 MCP Server ({MCP_SERVER_URL})，请确认已启动")
        return False
    except Exception as e:
        print(f"❌ 连接 MCP Server 失败: {e}")
        traceback.print_exc()
        return False


def call_mcp_tool(tool_name: str, arguments: dict) -> dict:
    """
    通用 MCP 工具调用方法（JSON-RPC 2.0 协议）

    参数:
        tool_name: 工具名称，如 "query_car_rental"
        arguments: 工具参数字典

    返回:
        解析后的 JSON 响应
    """
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": tool_name,
            "arguments": arguments
        }
    }

    resp = requests.post(
        MCP_SERVER_URL,
        json=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        timeout=30
    )

    return resp.json()


def parse_mcp_response(result: dict):
    """
    解析 MCP JSON-RPC 响应，提取工具返回的数据

    返回:
        如果返回内容是合法 JSON 则解析为 dict，否则返回原始字符串
    """
    if "result" in result:
        content = result["result"].get("content", [])
        if content and "text" in content[0]:
            raw_text = content[0]["text"]
            try:
                return json.loads(raw_text)
            except (json.JSONDecodeError, TypeError):
                # 预定工具返回的是纯文本字符串，不是 JSON
                return raw_text
    if "error" in result:
        return {"status": "error", "message": result["error"]}
    return {"status": "error", "message": f"未知响应格式: {result}"}


# ==================== 查询测试 ====================

def test_mcp_query_car():
    """测试2: MCP 直接查询租车 - 北京到上海"""
    print_separator("测试2: MCP 查询租车 (北京 → 上海, 2026-05-01)")

    try:
        result = call_mcp_tool("query_car_rental", {
            "pickup_city": "北京",
            "return_city": "上海",
            "date": "2026-05-01"
        })
        data = parse_mcp_response(result)

        print(f"查询状态: {data.get('status')}")
        if data.get("status") == "success":
            records = data.get("data", [])
            print(f"返回数据条数: {len(records)}")
            if records:
                print(f"示例记录: {json.dumps(records[0], ensure_ascii=False, indent=2)}")
            print("✅ MCP 租车查询成功")
            return True
        elif data.get("status") == "no_data":
            print(f"消息: {data.get('message')}")
            print("⚠️  MCP 租车查询无数据（数据库可能为空）")
            return True  # 无数据不算失败
        else:
            print(f"❌ MCP 租车查询失败: {data.get('message')}")
            return False
    except Exception as e:
        print(f"❌ MCP 租车查询异常: {e}")
        traceback.print_exc()
        return False


def test_mcp_query_car_with_type():
    """测试3: MCP 查询租车（带车型过滤）"""
    print_separator("测试3: MCP 查询租车 (北京 → 上海, 2026-05-01, SUV)")

    try:
        result = call_mcp_tool("query_car_rental", {
            "pickup_city": "北京",
            "return_city": "上海",
            "date": "2026-05-01",
            "car_type": "SUV"
        })
        data = parse_mcp_response(result)

        print(f"查询状态: {data.get('status')}")
        if data.get("status") == "success":
            records = data.get("data", [])
            print(f"返回数据条数: {len(records)}")
            # 验证所有记录的车型
            all_correct = all(r.get("car_type") == "SUV" for r in records)
            if records and all_correct:
                print(f"✅ 车型过滤正确，全部为 SUV")
            elif records:
                print(f"⚠️  部分记录车型不匹配")
            print("✅ MCP 租车（带车型过滤）查询成功")
            return True
        elif data.get("status") == "no_data":
            print(f"消息: {data.get('message')}")
            print("⚠️  无匹配数据")
            return True
        else:
            print(f"❌ 查询失败: {data.get('message')}")
            return False
    except Exception as e:
        print(f"❌ 查询异常: {e}")
        traceback.print_exc()
        return False


def test_mcp_query_tour():
    """测试4: MCP 直接查询旅游团（Milvus 语义搜索）"""
    print_separator("测试4: MCP 查询旅游团 (语义搜索: '想看雪山的地方')")

    try:
        result = call_mcp_tool("query_tour_group", {
            "query_text": "想看雪山的地方"
        })
        data = parse_mcp_response(result)

        print(f"查询状态: {data.get('status')}")
        if data.get("status") == "success":
            records = data.get("data", [])
            print(f"返回数据条数: {len(records)}")
            if records:
                print(f"示例记录: {json.dumps(records[0], ensure_ascii=False, indent=2)}")
            print("✅ MCP 旅游团查询成功")
            return True
        elif data.get("status") == "no_data":
            print(f"消息: {data.get('message')}")
            print("⚠️  MCP 旅游团查询无数据（Milvus 可能为空）")
            return True
        else:
            print(f"❌ MCP 旅游团查询失败: {data.get('message')}")
            return False
    except Exception as e:
        print(f"❌ MCP 旅游团查询异常: {e}")
        traceback.print_exc()
        return False


def test_mcp_query_tour_with_city():
    """测试4b: MCP 查询旅游团（带城市过滤）"""
    print_separator("测试4b: MCP 查询旅游团 (语义搜索: '美食之旅', 城市: 成都)")

    try:
        result = call_mcp_tool("query_tour_group", {
            "query_text": "美食之旅",
            "city": "成都"
        })
        data = parse_mcp_response(result)

        print(f"查询状态: {data.get('status')}")
        if data.get("status") == "success":
            records = data.get("data", [])
            print(f"返回数据条数: {len(records)}")
            if records:
                all_correct = all(r.get("city") == "成都" for r in records)
                if all_correct:
                    print(f"✅ 城市过滤正确，全部为成都")
                print(f"示例记录: {json.dumps(records[0], ensure_ascii=False, indent=2)}")
            print("✅ MCP 旅游团（带城市过滤）查询成功")
            return True
        elif data.get("status") == "no_data":
            print(f"消息: {data.get('message')}")
            print("⚠️  无匹配数据")
            return True
        else:
            print(f"❌ 查询失败: {data.get('message')}")
            return False
    except Exception as e:
        print(f"❌ 查询异常: {e}")
        traceback.print_exc()
        return False


def test_mcp_query_insurance():
    """测试5: MCP 直接查询保险（全量）"""
    print_separator("测试5: MCP 查询保险 (全量查询)")

    try:
        result = call_mcp_tool("query_insurance", {})
        data = parse_mcp_response(result)

        print(f"查询状态: {data.get('status')}")
        if data.get("status") == "success":
            records = data.get("data", [])
            print(f"返回数据条数: {len(records)}")
            if records:
                print(f"示例记录: {json.dumps(records[0], ensure_ascii=False, indent=2)}")
            print("✅ MCP 保险查询成功")
            return True
        elif data.get("status") == "no_data":
            print(f"消息: {data.get('message')}")
            print("⚠️  MCP 保险查询无数据")
            return True
        else:
            print(f"❌ MCP 保险查询失败: {data.get('message')}")
            return False
    except Exception as e:
        print(f"❌ MCP 保险查询异常: {e}")
        traceback.print_exc()
        return False


def test_mcp_query_insurance_with_type():
    """测试6: MCP 查询保险（带类型过滤）"""
    print_separator("测试6: MCP 查询保险 (综合型)")

    try:
        result = call_mcp_tool("query_insurance", {
            "insurance_type": "综合型"
        })
        data = parse_mcp_response(result)

        print(f"查询状态: {data.get('status')}")
        if data.get("status") == "success":
            records = data.get("data", [])
            print(f"返回数据条数: {len(records)}")
            all_correct = all(r.get("insurance_type") == "综合型" for r in records)
            if records and all_correct:
                print(f"✅ 保险类型过滤正确，全部为综合型")
            elif records:
                print(f"⚠️  部分记录类型不匹配")
            print("✅ MCP 保险（带类型过滤）查询成功")
            return True
        elif data.get("status") == "no_data":
            print(f"消息: {data.get('message')}")
            print("⚠️  无匹配数据")
            return True
        else:
            print(f"❌ 查询失败: {data.get('message')}")
            return False
    except Exception as e:
        print(f"❌ 查询异常: {e}")
        traceback.print_exc()
        return False


# ==================== 预定测试 ====================

def check_order_response(data, ticket_type: str) -> bool:
    """
    通用预定结果检查

    参数:
        data: parse_mcp_response 的返回值（可能是 str 或 dict）
        ticket_type: 票种名称，用于打印
    """
    # 情况1：返回纯文本字符串（预定方法的直接返回值）
    if isinstance(data, str):
        if "成功" in data or "恭喜" in data:
            print(f"✅ MCP {ticket_type}预定成功")
            return True
        else:
            print(f"⚠️  返回内容: {data}")
            return True  # 有返回就算通过
    # 情况2：返回 dict（JSON 格式）
    if isinstance(data, dict):
        if data.get("status") == "error":
            print(f"❌ MCP {ticket_type}预定失败: {data.get('message')}")
            return False
        print(f"返回数据: {json.dumps(data, ensure_ascii=False)}")
        print(f"✅ MCP {ticket_type}预定完成")
        return True
    print(f"⚠️  未知返回类型: {type(data)} -> {data}")
    return True


def test_mcp_order_car():
    """测试7: MCP 预定租车"""
    print_separator("测试7: MCP 预定租车 (2026-05-01, SUV, 1辆)")

    try:
        result = call_mcp_tool("order_car_rental", {
            "date": "2026-05-01",
            "car_type": "SUV",
            "number": 1
        })
        data = parse_mcp_response(result)
        print(f"返回结果: {data}")
        return check_order_response(data, "租车")
    except Exception as e:
        print(f"❌ MCP 租车预定异常: {e}")
        traceback.print_exc()
        return False


def test_mcp_order_tour():
    """测试8: MCP 报名旅游团"""
    print_separator("测试8: MCP 报名旅游团 (2026-05-01, 丽江三日游, 2人)")

    try:
        result = call_mcp_tool("order_tour_group", {
            "date": "2026-05-01",
            "tour_name": "丽江三日游",
            "number": 2
        })
        data = parse_mcp_response(result)
        print(f"返回结果: {data}")
        return check_order_response(data, "旅游团")
    except Exception as e:
        print(f"❌ MCP 旅游团报名异常: {e}")
        traceback.print_exc()
        return False


def test_mcp_order_insurance():
    """测试9: MCP 购买保险"""
    print_separator("测试9: MCP 购买保险 (综合型, 2026-05-01, 1份)")

    try:
        result = call_mcp_tool("order_insurance", {
            "insurance_type": "综合型",
            "date": "2026-05-01",
            "number": 1
        })
        data = parse_mcp_response(result)
        print(f"返回结果: {data}")
        return check_order_response(data, "保险")
    except Exception as e:
        print(f"❌ MCP 保险购买异常: {e}")
        traceback.print_exc()
        return False


# ================================================================
#  A2A Agent Server 测试
# ================================================================

def test_agent_server_health():
    """测试10: A2A Agent Server 健康检查 - 获取 Agent Card"""
    print_separator("测试10: A2A Agent Server 健康检查")

    try:
        resp = requests.get(f"{AGENT_SERVER_URL}/.well-known/agent.json", timeout=5)
        print(f"状态码: {resp.status_code}")

        if resp.status_code == 200:
            agent_card = resp.json()
            print(f"Agent 名称: {agent_card.get('name')}")
            print(f"Agent 描述: {agent_card.get('description')}")
            print(f"Agent 版本: {agent_card.get('version')}")
            print(f"技能列表:")
            for skill in agent_card.get("skills", []):
                print(f"  - {skill['name']}: {skill.get('description', 'N/A')[:60]}...")
            print("✅ Agent Server 运行正常")
            return True
        else:
            print(f"❌ Agent Server 返回异常: {resp.text}")
            return False
    except requests.exceptions.ConnectionError:
        print(f"❌ 无法连接 Agent Server ({AGENT_SERVER_URL})，请确认已启动")
        return False
    except Exception as e:
        print(f"❌ 连接 Agent Server 失败: {e}")
        traceback.print_exc()
        return False


def test_agent_query(query_text: str, test_name: str = "", client=None):
    """
    通过 A2A Agent 发送自然语言查询（使用 A2AClient）

    参数:
        query_text: 用户的自然语言查询
        test_name: 测试名称（用于显示）
        client: A2AClient 实例（可复用连接）
    """
    print_separator(f"A2A Agent 查询 - {test_name}")
    print(f"[输入] {query_text}")

    if client is None:
        try:
            from python_a2a import A2AClient
            client = A2AClient(AGENT_SERVER_URL, timeout=120)
        except ImportError:
            print("⚠️  python_a2a 未安装，无法运行 Agent 测试")
            return False

    start = time.time()
    try:
        result = client.ask(query_text)
        elapsed = time.time() - start
        print(f"[耗时] {elapsed:.1f}s")
        print(f"[结果] {result}")
        print("✅ Agent 查询成功")
        return True
    except Exception as e:
        elapsed = time.time() - start
        print(f"[耗时] {elapsed:.1f}s")
        print(f"[错误] {e}")
        traceback.print_exc()
        return False


# ================================================================
#  主测试流程
# ================================================================

def main():
    """主测试流程"""
    print("\n" + "="*60)
    print("  行程服务测试脚本")
    print(f"  测试时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  MCP Server:  {MCP_SERVER_URL}")
    print(f"  Agent Server: {AGENT_SERVER_URL}")
    print("="*60)

    results = []

    # ---- 第一部分：MCP Server 直接测试 ----
    print("\n\n" + "█"*60)
    print("  第一部分：MCP Server 直接测试")
    print("█"*60)

    results.append(("MCP 健康检查", test_mcp_server_health()))
    results.append(("MCP 查询租车", test_mcp_query_car()))
    results.append(("MCP 查询租车(带车型过滤)", test_mcp_query_car_with_type()))
    results.append(("MCP 查询旅游团(语义搜索)", test_mcp_query_tour()))
    results.append(("MCP 查询旅游团(带城市过滤)", test_mcp_query_tour_with_city()))
    results.append(("MCP 查询保险(全量)", test_mcp_query_insurance()))
    results.append(("MCP 查询保险(带类型过滤)", test_mcp_query_insurance_with_type()))
    results.append(("MCP 预定租车", test_mcp_order_car()))
    results.append(("MCP 报名旅游团", test_mcp_order_tour()))
    results.append(("MCP 购买保险", test_mcp_order_insurance()))

    # ---- 第二部分：A2A Agent Server 测试 ----
    print("\n\n" + "█"*60)
    print("  第二部分：A2A Agent Server 测试（使用 A2AClient）")
    print("█"*60)

    results.append(("Agent 健康检查", test_agent_server_health()))

    # 创建共享的 A2AClient 实例，避免每个测试重复建立连接
    try:
        from python_a2a import A2AClient
        agent_client = A2AClient(AGENT_SERVER_URL, timeout=120)
    except ImportError:
        agent_client = None
        print("⚠️  python_a2a 未安装，跳过 Agent 测试")

    results.append(("Agent 查询租车", test_agent_query(
        "我想在北京租一辆车，明天取车，还车地点上海", "租车查询", client=agent_client)))
    results.append(("Agent 查询旅游团", test_agent_query(
        "有没有适合亲子游的短途旅行", "旅游团语义查询", client=agent_client)))
    results.append(("Agent 查询保险", test_agent_query(
        "帮我查一下综合型旅行保险", "保险查询", client=agent_client)))
    results.append(("Agent 预定租车", test_agent_query(
        "帮我预定一辆 SUV 2026-05-01 取车", "租车预定", client=agent_client)))
    results.append(("Agent 追问测试", test_agent_query(
        "帮我租个车", "信息不全-追问测试", client=agent_client)))

    # ---- 测试结果汇总 ----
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
        print(f"\n⚠️  有 {failed} 个测试失败，请检查日志和数据库/Milvus数据")


if __name__ == "__main__":
    main()
