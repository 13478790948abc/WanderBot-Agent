"""
需求：实现基于A2A的统一票务服务器，处理用户的火车票、机票和演唱会票查询及预订请求

架构说明：
    本服务器是 WanderBot 系统中的另一个子代理（Sub-Agent），负责处理所有票务相关任务。
    它运行在独立的进程中（localhost:5006），通过 A2A（Agent2Agent）协议与主助手通信。

    与 weather_server 的区别：
    - weather_server 使用 LLM 生成 SQL，再通过 MCP 执行（Text-to-SQL 模式）
    - ticket_server 使用 LangChain Agent + MCP Tools 模式（工具调用模式）
      LLM 直接决定调用哪个 MCP 工具（火车票查询/机票查询/演唱会查询/预定），
      然后由 LangChain 的 AgentExecutor 自动完成工具调用和结果处理

    工作流程：
    1.
    2. 本服务器收到任务后，提取用户的自然语言查询
    3. 使用 LangChain Agent（基于工具调用的 Agent）处理查询：
       a. LLM 分析用户输入，决定调用哪个 MCP 工具
       b. LangChain 自动调用 MCP Server 的工具（端口 8001）
       c. 工具返回结果后，LLM 将结果格式化为友好的中文回复
    4. 将结果返回给主助手

    涉及的关键技术：
    - LangChain Agent: 一种让 LLM 自主选择和使用工具的框架
    - Tool Calling Agent: 一种 Agent 类型，LLM 以结构化格式调用工具
    - MCP Tools: MCP Server 提供的工具，本系统中包括火车票查询、机票查询等
    - AgentExecutor: LangChain 的执行器，负责运行 Agent 循环（思考→调用工具→处理结果→继续）

    MCP Server（端口 8001）提供的工具包括：
    - 火车票查询工具
    - 机票查询工具
    - 演唱会门票查询工具
    - 火车票预定工具
    - 机票预定工具
    - 演唱会门票预定工具
"""

# ==================== 逻辑流程图 ====================
#
#  ┌─────────────────────────────────────────────────────────────────┐
#  │                        主程序入口 (__main__)                      │
#  │  1. 创建 TicketServer 实例                                        │
#  │    │
#  │  2. run_server(ticket_server, host, port=5006)                   │
#  └──────────────────────────────┬──────────────────────────────────┘
#                                 ▼
#  ┌─────────────────────────────────────────────────────────────────┐
#  │                     模块加载 & 全局初始化                            │
#  │  ┌─────────────────────┐    ┌──────────────────────────────┐    │
#  │  │ 1. 初始化 LLM        │    │ 2. 定义 AgentCard             │    │
#  │  │    ChatOpenAI(...)   │    │    - name: TicketAssistant    │    │
#  │  │    (model/base_url/  │    │    - 6 个 AgentSkill:         │    │
#  │  │     api_key/temp)    │    │      查询: 火车/机票/演唱会      │    │
#  │  └─────────────────────┘    │      预定: 火车/机票/演唱会      │    │
#  │                              └──────────────┬───────────────┘    │
#  └─────────────────────────────────────────────┼───────────────────┘
#                                                ▼
#  ┌─────────────────────────────────────────────────────────────────┐
#  │                    TicketServer.__init__()                        │
#  │    super().__init__(agent_card=agent_card)                       │
#  └──────────────────────────────┬──────────────────────────────────┘
#                                 ▼  (主助手通过 A2A 发送 Task)
#  ┌─────────────────────────────────────────────────────────────────┐
#  │                    TicketServer.handle_task(task)                 │
#  │                                                                 │
#  │  5.1 提取用户查询: query = task.message["content"]                │
#  │        │                                                        │
#  │        ▼                                                        │
#  │  5.2 获取 MCP 工具集: tools = to_langchain_tool(MCP_URL:8001)    │
#  │        │                                                        │
#  │        ▼                                                        │
#  │  5.3 构建 Prompt: ChatPromptTemplate                              │
#  │        │  system: 角色说明 + 参数校验要求 + 当前日期                  │
#  │        │  human:  {input}                                        │
#  │        │  placeholder: {agent_scratchpad}                        │
#  │        ▼                                                        │
#  │  5.4 构建 Agent:                                                  │
#  │        create_tool_calling_agent(llm, tools, prompt)              │
#  │        AgentExecutor(agent, tools, verbose=True)                  │
#  │        │                                                        │
#  │        ▼                                                        │
#  │  5.5 执行 Agent 循环: agent_executor.invoke()                      │
#  │        ┌──────────────────────────────────────┐                  │
#  │        │  LLM 分析输入 → 选择 MCP 工具           │                  │
#  │        │  → 调用工具(端口 8001) → 获取结果        │                  │
#  │        │  → 格式化为中文回复                     │                  │
#  │        └──────────────────────────────────────┘                  │
#  │        │                                                        │
#  │        ▼                                                        │
#  │  5.6 结果分支处理:                                                  │
#  │        │                                                        │
#  │        ├─ "缺少" in output                                        │
#  │        │   → TaskState.INPUT_REQUIRED                             │
#  │        │   → 返回追问信息                                          │
#  │        │                                                        │
#  │        ├─ 正常输出                                                │
#  │        │   → TaskState.COMPLETED                                  │
#  │        │   → artifacts = [格式化结果]                              │
#  │        │                                                        │
#  │        └─ Exception                                             │
#  │            → TaskState.FAILED                                     │
#  │            → 错误信息                                             │
#  │                                                                 │
#  └──────────────────────────────┬──────────────────────────────────┘
#                                 ▼
#                          返回 task 给主助手
#
# ==================== 导入依赖 ====================
import asyncio  # 异步IO库

# from mcp import ClientSession  # MCP 客户端会话
# from mcp.client.streamable_http import streamablehttp_client  # MCP HTTP 流式客户端

from python_a2a import A2AServer, run_server, AgentCard, AgentSkill, TaskStatus, TaskState
# A2AServer: A2A 服务器基类
# run_server: 启动服务器的函数
# AgentCard: 代理卡片
# AgentSkill: 代理技能
# TaskStatus: 任务状态对象
# TaskState: 任务状态枚举（COMPLETED / FAILED / INPUT_REQUIRED）

from langchain_openai import ChatOpenAI  # LangChain 的大模型接口
from langgraph.prebuilt import create_react_agent
# create_react_agent: 创建基于 ReAct 模式的 Agent（替代旧版 create_tool_calling_agent + AgentExecutor）

import requests  # HTTP 请求，用于调用 MCP Server（create_mcp_tools 中使用）
import json  # JSON 处理，用于解析工具返回结果
from datetime import datetime  # 时间处理

import os
import sys
# 将项目根目录加入 sys.path，使导入不依赖项目文件夹名称和启动方式
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import Config  # 项目配置
from create_logger import logger  # 日志模块
from shared_memory import parse_agent_payload, build_agent_input, create_memory_tools, MEMORY_TOOL_PROMPT  # 全局共享记忆

# 1. 初始化大模型

conf = Config()

# 初始化LLM
llm = ChatOpenAI(
    model=conf.model_name,
    base_url=conf.base_url,
    api_key=conf.api_key,
    temperature=conf.temperature
)
# 2. 定义AgentCard，6个skill

# ==================== Agent Card（代理卡片） ====================
# 描述票务代理的能力、技能等信息
# 主助手通过这个卡片决定是否将票务相关任务路由到这个代理
# TODO 这里的6个skill作用：是给主路由在选择子Agent的时候作为参考使用的，和MCP层的工具没有对应的关系。可以将6个skill合成2个，
# 1. 查询票务（火车票、机票、演唱会） 2. 预定票（火车票、机票、演唱会）
agent_card = AgentCard(
    name="TicketAssistant",  # 代理名称
    description="基于 LangChain 提供票务查询和预订服务的统一助手",  # 代理描述
    url="http://localhost:5006",  # 代理的访问地址
    version="2.0.0",  # 版本号
    capabilities={"streaming": True, "memory": True},  # 支持的能力
    skills=[
        # 技能1：火车票查询
        AgentSkill(
            name="query train tickets",
            description="查询火车票/火车票，支持指定出发城市、到达城市、日期和座位类型",
            examples=["火车票 北京 上海 2025-07-31", "北京到广州的高铁 明天 二等座"]
        ),
        # 技能2：机票查询
        AgentSkill(
            name="query flight tickets",
            description="查询机票/航班，支持指定出发城市、到达城市、日期和舱位类型",
            examples=["机票 北京 上海 2025-07-31", "北京到深圳的机票 后天 经济舱"]
        ),
        # 技能3：演唱会门票查询
        AgentSkill(
            name="query concert tickets",
            description="查询演唱会门票，支持指定城市、艺人、日期和票档类型",
            examples=["演唱会 北京 刀郎 2025-08-23", "周杰伦演唱会门票 上海"]
        ),
        # 技能4：火车票预定
        AgentSkill(
            name="order train tickets",
            description="根据车次、座位类型和数量预定火车票",
            examples=["预定G1次列车 2025-11-15 北京到上海 二等座 1张"]
        ),
        # 技能5：机票预定
        AgentSkill(
            name="order flight tickets",
            description="根据航班号、舱位类型和数量预定机票",
            examples=["预定MU5101 2025-12-11 上海到北京 公务舱 2张"]
        ),
        # 技能6：演唱会门票预定
        AgentSkill(
            name="order concert tickets",
            description="根据艺人、场地、日期、票档和数量预定演唱会门票",
            examples=["预定刀郎演唱会 2025-08-23 北京 看台票 2张"]
        )
    ]
)

MCP_URL = 'http://127.0.0.1:8001'


def create_mcp_tools(mcp_url: str) -> list:
    """
    从 MCP Server 发现工具并创建 LangChain BaseTool 列表
    （替代 python_a2a 的 to_langchain_tool，解决新版 LangChain 中 Tool 类被移除的兼容性问题）

    工作流程：
    1. GET /tools 获取 MCP Server 提供的工具列表
    2. 为每个工具创建 BaseTool 子类实例，内部通过 JSON-RPC 调用 MCP Server
    3. 使用 Pydantic BaseModel 定义严格的输入 Schema，确保参数正确传递
    """
    from langchain_core.tools import BaseTool
    from pydantic import BaseModel, Field, create_model
    from typing import Optional

    # 步骤1：发现可用工具
    resp = requests.get(f"{mcp_url}/tools", timeout=10)
    resp.raise_for_status()
    tools_info = resp.json()
    logger.info(f"MCP Server ({mcp_url}) 提供 {len(tools_info)} 个工具")

    # 步骤2：为每个工具创建 BaseTool 子类包装
    langchain_tools = []
    for tool_info in tools_info:
        name = tool_info["name"]
        description = tool_info["description"]
        parameters = tool_info.get("parameters", {})

        # 根据 MCP 工具的参数定义，动态创建 Pydantic Input Model
        fields = {}
        props = parameters.get("properties", {})
        required = parameters.get("required", [])
        for param_name, param_info in props.items():
            param_type = {"string": str, "integer": int, "number": float, "boolean": bool}.get(
                param_info.get("type", "string"), str
            )
            param_desc = param_info.get("description", param_name)
            if param_name in required:
                fields[param_name] = (param_type, Field(..., description=param_desc))
            else:
                # 可选参数允许 LLM 显式传 null，类型需为 Optional
                fields[param_name] = (Optional[param_type], Field(None, description=param_desc))

        input_model = create_model(f"{name}_Input", __base__=BaseModel, **fields)

        def make_tool_class(tool_name, tool_desc, tool_url, schema):
            """为每个 MCP 工具创建一个 BaseTool 子类"""

            class MCPTool(BaseTool):
                name: str = tool_name
                description: str = tool_desc
                args_schema: type = schema

                def _run(self, **kwargs):
                    """通过 JSON-RPC 调用 MCP Server，带重试机制"""
                    import time as _time
                    last_error = None
                    for attempt in range(3):
                        try:
                            payload = {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "tools/call",
                                "params": {"name": tool_name, "arguments": kwargs}
                            }
                            r = requests.post(
                                tool_url,
                                json=payload,
                                headers={"Content-Type": "application/json; charset=utf-8"},
                                timeout=60
                            )
                            result = r.json()
                            if "result" in result and result["result"]:
                                content = result["result"].get("content", [])
                                if content and isinstance(content, list) and "text" in content[0]:
                                    return content[0]["text"]
                            if "error" in result and result["error"]:
                                last_error = result["error"].get("message", "Unknown error")
                                logger.warning(f"MCP工具 {tool_name} 返回错误 (尝试{attempt+1}/3): {last_error}")
                            else:
                                last_error = f"Unexpected response: {str(result)[:200]}"
                                logger.warning(f"MCP工具 {tool_name} 异常响应 (尝试{attempt+1}/3)")
                        except Exception as e:
                            last_error = str(e)
                            logger.warning(f"MCP工具 {tool_name} 调用异常 (尝试{attempt+1}/3): {last_error}")
                        if attempt < 2:
                            _time.sleep(1)
                    return f"Error: MCP tool '{tool_name}' failed after 3 attempts. Last error: {last_error}"

            return MCPTool()

        lc_tool = make_tool_class(name, description, mcp_url, input_model)
        langchain_tools.append(lc_tool)
        logger.info(f"已创建 LangChain 工具: {name} (BaseTool子类)")

    return langchain_tools


def has_successful_tool_call(messages) -> bool:
    """
    判断 Agent 是否成功调用过 MCP 工具（基于消息流中的 ToolMessage）。

    比对最终回复做关键词匹配更可靠：完整的查询结果里可能包含
    "请提供/还需要"等礼貌用语，关键词匹配会误判为追问；
    而只要工具被成功调用并返回有效数据，就说明查询/预订已完成。
    """
    for m in messages:
        if getattr(m, "type", "") != "tool":
            continue
        content = str(m.content)
        if content.startswith("Error:"):
            continue
        try:
            data = json.loads(content)
            if isinstance(data, dict) and data.get("status") in ("error", "no_data"):
                continue
        except (ValueError, TypeError):
            pass  # 非JSON内容（如预订成功文本）视为成功调用
        return True
    return False


# 3. 定义类，继承A2AServer
class TicketServer(A2AServer):
    # 4. 实现初始化
    def __init__(self):
        super().__init__(agent_card=agent_card)

    # 5. 实现handle_task
    # 接收用户的请求，使用langchain-agent自动去调用对应的工具集
    def handle_task(self, task):
        # 5.1 从task里面获取message
        # A2A协议中，message.content 是 {"text": "...", "type": "text"} 格式
        # 需要提取 text 字段作为字符串传给 LangChain Agent
        logger.info(f"收到任务: {task.id if hasattr(task, 'id') else 'unknown'}")
        logger.info(f"任务消息原始格式: {task.message}")

        content = (task.message or {}).get("content", {})
        logger.info(f"提取的content: {content}, 类型: {type(content)}")

        # 解析主助手载荷：{"history", "query", "user_id", "shared_memory"}，兼容旧版纯文本
        payload = parse_agent_payload(content)
        query = payload["query"]
        logger.info(f"最终提取的query: {query}, user_id: {payload['user_id']}")

        # 5.2 获取MCP Server所有的工具集（tools）
        # 使用自定义 create_mcp_tools（基于 BaseTool）替代 python_a2a 的 to_langchain_tool，
        # 解决新版 LangChain 中 Tool 类被移除的兼容性问题
        tools = create_mcp_tools(MCP_URL)
        # 挂载绑定 user_id 的共享记忆工具（recall_memory / remember_fact）
        # user_id 由服务端注入，LLM 无法伪造，保证跨用户隔离
        if payload["user_id"] is not None:
            tools += create_memory_tools(payload["user_id"], source_agent="TicketAssistant")
        # 5.3 构建系统提示词
        current_date = datetime.now().strftime('%Y-%m-%d')
        system_prompt = f"""你是一个票务预定助手，能够调用工具来完成火车票、飞机票或演出票的查询与预定。当前日期：{current_date}。

核心规则（必须严格遵守）：
1. 当用户说【预定】、【订票】、【帮我订】时，你**必须完成预定操作**，调用对应的预定工具（order_train/order_flight/order_concert）。绝对不能只查询不预定，也不能回复【如需预订请告知】。
2. 当用户只说【查询】、【查一下】时，只需调用查询工具，不需要预定。
3. **多个预订任务必须按顺序逐一完成**：如果用户请求中包含多个预订（如火车票+演唱会），你必须依次完成所有预订，不能遗漏任何一个。

工作流程（预定场景）：
1. 分析用户请求，提取所有需要预定的票务信息
2. 对于每一项票务：
   a. 先使用查询工具（query_train/query_flight/query_concert）查找可用票务
   b. 从查询结果中选择最匹配用户需求的选项（如用户指定了座位类型则按指定选，否则选性价比高的）
   c. **立即调用预定工具（order_train/order_flight/order_concert）完成该项预定**
3. 重复步骤2，直到所有票务都预定完成
4. 返回所有预定成功的汇总结果

参数处理规则：
- 如果用户未指定日期，可使用当前日期或近期日期进行查询
- 演唱会查询：只需提供艺人名称即可查询，城市和日期为可选参数
- 演唱会预定：必须提供艺人名称和票类型，场馆和日期可从查询结果中获取
- 火车票/机票查询：日期为必填参数，如果用户未指定则使用当前日期
- 预定数量默认为1张，除非用户明确指定了其他数量
- 如果确实缺少必要信息无法调用工具，请向用户追问，不能自己编撰参数

时间逻辑注意：
- 如果用户同时预定了交通票和演出票，确保交通到达时间早于演出开始时间，选择合理的车次/航班

示例：用户说"帮我预定北京到成都的高铁票，二等座，再预定薛之谦的演唱会"
你应该：
1. 查询火车票（query_train: 北京->成都，日期，二等座）
2. 预定火车票（order_train: 选择最合适的车次）
3. 查询演唱会票（query_concert: artist="薛之谦"）
4. 预定演唱会票（order_concert: artist="薛之谦"，从查询结果中获取ticket_type，number=1）
5. 返回两个预订都成功的汇总信息"""
        # 启用记忆工具时，追加记忆工具使用说明
        if payload["user_id"] is not None:
            system_prompt += MEMORY_TOOL_PROMPT

        # 5.4 构建Agent（使用 create_react_agent 替代旧版 create_tool_calling_agent + AgentExecutor）
        agent = create_react_agent(
            model=llm,
            tools=tools,
            prompt=system_prompt,
        )
        # 5.5 执行请求Agent的invoke
        try:
            # 组装输入：长期记忆快照 + 对话历史 + 当前请求
            result = agent.invoke({"messages": [("human", build_agent_input(payload))]})
            # 从返回的消息列表中提取最后一条 AI 消息的内容
            ai_messages = [msg for msg in result["messages"] if msg.type == "ai" and msg.content]
            output = ai_messages[-1].content if ai_messages else "未能获取到回复"
            # 5.6 根据返回结果封装Task.Status和artifacts
            # ① 缺少参数：检查多种追问表达方式
            need_input_keywords = ["缺少", "请问您要", "请提供", "需要您提供",
                                  "请告诉我", "还需要", "请问您想", "请确认以下"]
            # 仅在未成功调用工具时才按关键词判断追问，
            # 避免完整查询结果中的礼貌用语被误判为 INPUT_REQUIRED
            if not has_successful_tool_call(result["messages"]) and any(kw in output for kw in need_input_keywords):
                task.status = TaskStatus(
                    state=TaskState.INPUT_REQUIRED,
                    message={"role": "agent", "content": {"text": output}}
                )
            else:
                # ② 运行成功
                task.status = TaskStatus(
                    state=TaskState.COMPLETED,
                    message={"role": "agent", "content": {"text": "运行成功"}}
                )
                task.artifacts = [{"parts": [{"type": "text", "text": output}]}]
            return task
        except Exception as e:
            # ③ 运行失败
            task.status = TaskStatus(TaskState.FAILED,

                                     message={"role": "agent", "content": {"text": f"agent执行失败：{e}"}}
                                     )
            return task
if __name__ == "__main__":
    # 创建票务查询服务器实例
    ticket_server = TicketServer()

    # 打印服务器信息，方便确认启动状态
    print("\n=== 服务器信息 ===")
    print(f"名称: {ticket_server.agent_card.name}")
    print(f"描述: {ticket_server.agent_card.description}")
    print("\n技能:")
    for skill in ticket_server.agent_card.skills:
        print(f"- {skill.name}: {skill.description}")

    # 启动 A2A 服务器，监听 5006 端口
    # 主助手会通过 http://localhost:5006 连接本服务器
    run_server(ticket_server, host="127.0.0.1", port=5006)
