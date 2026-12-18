"""
测试 Weather A2A Agent (端口 5005)
通过 A2AClient 发送任务，验证 Agent + MCP 的完整链路
"""
import sys
import io
import time
import traceback

# 修复 Windows 控制台 GBK 编码问题，强制使用 UTF-8 输出
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

from python_a2a import A2AClient

AGENT_URL = "http://127.0.0.1:5005"

def run_test(name: str, query: str, client: A2AClient):
    """运行单个测试用例并打印结果"""
    print(f"\n{'='*60}")
    print(f"[测试] {name}")
    print(f"[输入] {query}")
    print(f"{'-'*60}")
    start = time.time()
    try:
        result = client.ask(query)
        elapsed = time.time() - start
        print(f"[耗时] {elapsed:.1f}s")
        print(f"[结果] {result}")
        return True
    except Exception as e:
        elapsed = time.time() - start
        print(f"[耗时] {elapsed:.1f}s")
        print(f"[错误] {e}")
        traceback.print_exc()
        return False


def main():
    print("=" * 60)
    print("  Weather A2A Agent 测试套件")
    print(f"  Agent 地址: {AGENT_URL}")
    print("=" * 60)

    client = A2AClient(AGENT_URL, timeout=120)

    test_cases = [
        ("基本查询 - 北京明天天气", "北京明天天气怎么样？"),
        ("范围查询 - 上海未来3天", "上海未来3天的天气情况"),
        ("指定日期查询", "北京2025-12-20的天气"),
        ("追问测试 - 只给城市不给日期", "广州天气如何？"),
    ]

    passed = 0
    failed = 0
    for name, query in test_cases:
        ok = run_test(name, query, client)
        if ok:
            passed += 1
        else:
            failed += 1

    print(f"\n{'='*60}")
    print(f"  测试完成: 共 {passed + failed} 个, 通过 {passed} 个, 失败 {failed} 个")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
