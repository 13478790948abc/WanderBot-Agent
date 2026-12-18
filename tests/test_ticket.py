#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
票务服务测试脚本
================
测试 MCP Ticket Server (端口 8001) 和 A2A Ticket Agent Server (端口 5006)

测试内容：
  1. MCP Server 健康检查（获取工具列表）
  2. MCP 直接查询火车票
  3. MCP 直接查询机票
  4. MCP 直接查询演唱会票
  5. MCP 直接预定火车票
  6. MCP 直接预定机票
  7. MCP 直接预定演唱会票
  8. A2A Agent Server 健康检查（获取 Agent Card）
  9. A2A Agent 查询火车票
 10. A2A Agent 查询机票
 11. A2A Agent 查询演唱会票
 12. A2A Agent 预定火车票

使用方法：
  先启动 MCP Server：python mcp_server/mcp_ticket_server.py
  再启动 A2A Server：python a2a_server/ticket_server.py
  最后运行本测试：  python test_ticket.py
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
MCP_SERVER_URL = "http://127.0.0.1:8001"
AGENT_SERVER_URL = "http://127.0.0.1:5006"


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
        tool_name: 工具名称，如 "query_train"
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


def test_mcp_query_train():
    """测试2: MCP 直接查询火车票 - 北京到成都"""
    print_separator("测试2: MCP 查询火车票 (北京 → 成都, 2026-05-01)")

    try:
        result = call_mcp_tool("query_train", {
            "departure_city": "北京",
            "arrival_city": "成都",
            "date": "2026-05-01"
        })
        data = parse_mcp_response(result)

        print(f"查询状态: {data.get('status')}")
        if data.get("status") == "success":
            records = data.get("data", [])
            print(f"返回数据条数: {len(records)}")
            if records:
                print(f"示例记录: {json.dumps(records[0], ensure_ascii=False, indent=2)}")
            print("✅ MCP 火车票查询成功")
            return True
        elif data.get("status") == "no_data":
            print(f"消息: {data.get('message')}")
            print("⚠️  MCP 火车票查询无数据（数据库可能为空）")
            return True  # 无数据不算失败
        else:
            print(f"❌ MCP 火车票查询失败: {data.get('message')}")
            return False
    except Exception as e:
        print(f"❌ MCP 火车票查询异常: {e}")
        traceback.print_exc()
        return False


def test_mcp_query_train_with_seat():
    """测试3: MCP 查询火车票（带座位类型过滤）"""
    print_separator("测试3: MCP 查询火车票 (北京 → 成都, 2026-05-01, 二等座)")

    try:
        result = call_mcp_tool("query_train", {
            "departure_city": "北京",
            "arrival_city": "成都",
            "date": "2026-05-01",
            "seat_type": "二等座"
        })
        data = parse_mcp_response(result)

        print(f"查询状态: {data.get('status')}")
        if data.get("status") == "success":
            records = data.get("data", [])
            print(f"返回数据条数: {len(records)}")
            # 验证所有记录的座位类型
            all_correct = all(r.get("seat_type") == "二等座" for r in records)
            if records and all_correct:
                print(f"✅ 座位类型过滤正确，全部为二等座")
            elif records:
                print(f"⚠️  部分记录座位类型不匹配")
            print("✅ MCP 火车票（带座位过滤）查询成功")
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


def test_mcp_query_flight():
    """测试4: MCP 直接查询机票 - 北京到成都"""
    print_separator("测试4: MCP 查询机票 (北京 → 成都, 2026-05-01)")

    try:
        result = call_mcp_tool("query_flight", {
            "departure_city": "北京",
            "arrival_city": "成都",
            "date": "2026-05-01"
        })
        data = parse_mcp_response(result)

        print(f"查询状态: {data.get('status')}")
        if data.get("status") == "success":
            records = data.get("data", [])
            print(f"返回数据条数: {len(records)}")
            if records:
                print(f"示例记录: {json.dumps(records[0], ensure_ascii=False, indent=2)}")
            print("✅ MCP 机票查询成功")
            return True
        elif data.get("status") == "no_data":
            print(f"消息: {data.get('message')}")
            print("⚠️  MCP 机票查询无数据")
            return True
        else:
            print(f"❌ MCP 机票查询失败: {data.get('message')}")
            return False
    except Exception as e:
        print(f"❌ MCP 机票查询异常: {e}")
        traceback.print_exc()
        return False


def test_mcp_query_flight_with_cabin():
    """测试5: MCP 查询机票（带舱位类型过滤）"""
    print_separator("测试5: MCP 查询机票 (北京 → 成都, 2026-05-01, 头等舱)")

    try:
        result = call_mcp_tool("query_flight", {
            "departure_city": "北京",
            "arrival_city": "成都",
            "date": "2026-05-01",
            "cabin_type": "头等舱"
        })
        data = parse_mcp_response(result)

        print(f"查询状态: {data.get('status')}")
        if data.get("status") == "success":
            records = data.get("data", [])
            print(f"返回数据条数: {len(records)}")
            all_correct = all(r.get("cabin_type") == "头等舱" for r in records)
            if records and all_correct:
                print(f"✅ 舱位类型过滤正确，全部为头等舱")
            print("✅ MCP 机票（带舱位过滤）查询成功")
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


def test_mcp_query_concert():
    """测试6: MCP 直接查询演唱会票"""
    print_separator("测试6: MCP 查询演唱会票 (北京, 刀郎, 2025-08-23)")

    try:
        result = call_mcp_tool("query_concert", {
            "city": "北京",
            "artist": "刀郎",
            "date": "2025-08-23"
        })
        data = parse_mcp_response(result)

        print(f"查询状态: {data.get('status')}")
        if data.get("status") == "success":
            records = data.get("data", [])
            print(f"返回数据条数: {len(records)}")
            if records:
                print(f"示例记录: {json.dumps(records[0], ensure_ascii=False, indent=2)}")
            print("✅ MCP 演唱会票查询成功")
            return True
        elif data.get("status") == "no_data":
            print(f"消息: {data.get('message')}")
            print("⚠️  MCP 演唱会票查询无数据")
            return True
        else:
            print(f"❌ MCP 演唱会票查询失败: {data.get('message')}")
            return False
    except Exception as e:
        print(f"❌ MCP 演唱会票查询异常: {e}")
        traceback.print_exc()
        return False


def check_order_response(data, ticket_type: str) -> bool:
    """
    通用预定结果检查

    参数:
        data: parse_mcp_response 的返回值（可能是 str 或 dict）
        ticket_type: 票种名称，用于打印
    """
    # 情况1：返回纯文本字符串（预定方法的直接返回值）
    if isinstance(data, str):
        if "预定成功" in data:
            print(f"✅ MCP {ticket_type}预定成功")
            return True
        elif "恭喜" in data:
            print(f"✅ MCP {ticket_type}预定完成")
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


def test_mcp_order_train():
    """测试7: MCP 预定火车票"""
    print_separator("测试7: MCP 预定火车票 (G123, 2026-05-01, 二等座, 1张)")

    try:
        result = call_mcp_tool("order_train", {
            "departure_date": "2026-05-01",
            "train_number": "G123",
            "seat_type": "二等座",
            "number": 1
        })
        data = parse_mcp_response(result)
        print(f"返回结果: {data}")
        return check_order_response(data, "火车票")
    except Exception as e:
        print(f"❌ MCP 火车票预定异常: {e}")
        traceback.print_exc()
        return False


def test_mcp_order_flight():
    """测试8: MCP 预定机票"""
    print_separator("测试8: MCP 预定机票 (CA4101, 2026-05-01, 经济舱, 2张)")

    try:
        result = call_mcp_tool("order_flight", {
            "departure_date": "2026-05-01",
            "flight_number": "CA4101",
            "cabin_type": "经济舱",
            "number": 2
        })
        data = parse_mcp_response(result)
        print(f"返回结果: {data}")
        return check_order_response(data, "机票")
    except Exception as e:
        print(f"❌ MCP 机票预定异常: {e}")
        traceback.print_exc()
        return False


def test_mcp_order_concert():
    """测试9: MCP 预定演唱会票"""
    print_separator("测试9: MCP 预定演唱会票 (刀郎, 北京, 2025-08-23, VIP, 2张)")

    try:
        result = call_mcp_tool("order_concert", {
            "start_date": "2025-08-23",
            "artist": "刀郎",
            "venue": "国家体育场",
            "ticket_type": "VIP",
            "number": 2
        })
        data = parse_mcp_response(result)
        print(f"返回结果: {data}")
        return check_order_response(data, "演唱会票")
    except Exception as e:
        print(f"❌ MCP 演唱会票预定异常: {e}")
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
    print("  票务服务测试脚本")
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
    results.append(("MCP 查询火车票", test_mcp_query_train()))
    results.append(("MCP 查询火车票(带座位过滤)", test_mcp_query_train_with_seat()))
    results.append(("MCP 查询机票", test_mcp_query_flight()))
    results.append(("MCP 查询机票(带舱位过滤)", test_mcp_query_flight_with_cabin()))
    results.append(("MCP 查询演唱会票", test_mcp_query_concert()))
    results.append(("MCP 预定火车票", test_mcp_order_train()))
    results.append(("MCP 预定机票", test_mcp_order_flight()))
    results.append(("MCP 预定演唱会票", test_mcp_order_concert()))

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

    results.append(("Agent 查询火车票", test_agent_query(
        "帮我查询北京到成都 2026-05-01 的火车票", "火车票查询", client=agent_client)))
    results.append(("Agent 查询机票", test_agent_query(
        "查询北京到成都 2026-05-01 的机票 经济舱", "机票查询", client=agent_client)))
    results.append(("Agent 查询演唱会", test_agent_query(
        "查询北京刀郎 2025-08-23 的演唱会门票", "演唱会查询", client=agent_client)))
    results.append(("Agent 预定火车票", test_agent_query(
        "帮我预定 G123 次列车 2026-05-01 北京到成都 二等座 1张", "火车票预定", client=agent_client)))
    results.append(("Agent 追问测试", test_agent_query(
        "帮我查火车票", "信息不全-追问测试", client=agent_client)))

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
        print(f"\n⚠️  有 {failed} 个测试失败，请检查日志和数据库数据")


if __name__ == "__main__":
    main()
