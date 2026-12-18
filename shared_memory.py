"""
全局共享记忆客户端模块
======================
为主助手和子代理提供统一的共享记忆访问能力，包含三部分：

1. SharedMemoryClient —— 记忆 MCP Server 的 JSON-RPC 客户端
   - 绑定 user_id，所有读写自动携带，调用方无需（也无法）跨用户操作
   - 带重试与优雅降级：记忆服务不可用时返回空结果，绝不阻断对话主流程

2. parse_agent_payload —— 解析主助手经 A2A Task 发来的消息载荷
   - 新格式：{"history", "query", "user_id", "shared_memory"} JSON
   - 兼容旧格式：纯文本（无 user_id，不启用记忆工具）

3. create_memory_tools —— 为子代理创建绑定 user_id 的 LangChain 记忆工具
   - recall_memory / remember_fact 两个工具
   - user_id 在服务端闭包中注入，LLM 只能传 content/query，
     无法伪造 user_id 读写他人记忆（防越权）

数据流：
    主助手 ChatService
      ├─ 意图识别前: search_text(user_input) → 注入 prompt 的长期记忆上下文
      ├─ 调用子代理: Task 载荷携带 user_id + shared_memory 快照
      └─ 回复完成后: 异步提取事实 → save() 写入共享记忆
    子代理（天气/票务/行程）
      ├─ recall_memory: 检索主助手或其他子代理写入的记忆
      └─ remember_fact: 把本次对话发现的用户偏好写回，供所有 Agent 复用
"""

import json
import time

import requests

from config import Config
from create_logger import logger

conf = Config()


class SharedMemoryClient:
    """共享记忆 MCP 客户端：绑定 user_id，fail-soft（失败不抛异常）"""

    def __init__(self, user_id: int, source_agent: str = "WanderBot", mcp_url: str = None):
        self.user_id = int(user_id)
        self.source_agent = source_agent
        self.mcp_url = mcp_url or conf.memory_mcp_url

    def _call_tool(self, tool_name: str, arguments: dict, timeout: int = 30, retries: int = 2):
        """通过 JSON-RPC 2.0 调用记忆 MCP 工具，带重试；失败返回 None"""
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }
        for attempt in range(retries):
            try:
                r = requests.post(
                    self.mcp_url,
                    json=payload,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    timeout=timeout,
                )
                result = r.json()
                if "result" in result and result["result"]:
                    content = result["result"].get("content", [])
                    if content and isinstance(content, list) and "text" in content[0]:
                        return json.loads(content[0]["text"])
                if "error" in result and result["error"]:
                    logger.warning(f"共享记忆工具 {tool_name} 返回错误: {result['error']}")
            except Exception as e:
                logger.warning(f"共享记忆工具 {tool_name} 调用失败 (尝试{attempt + 1}/{retries}): {e}")
            if attempt < retries - 1:
                time.sleep(0.5)
        return None

    def save(self, content: str, category: str = "fact") -> bool:
        """保存一条长期记忆，返回是否成功（重复记忆也视为成功）"""
        result = self._call_tool("save_memory", {
            "user_id": self.user_id,
            "content": content,
            "category": category,
            "source_agent": self.source_agent,
        })
        return bool(result and result.get("status") in ("success", "duplicate"))

    def search(self, query: str, top_k: int = 3) -> list:
        """语义检索长期记忆，返回记忆字典列表；服务不可用时返回 []"""
        # 检索在对话主链路上：短超时、不重试，避免记忆服务故障拖慢回复
        result = self._call_tool("search_memory", {
            "user_id": self.user_id, "query": query, "top_k": top_k,
        }, timeout=10, retries=1)
        if result and result.get("status") == "success":
            return result.get("data", [])
        return []

    def search_text(self, query: str, top_k: int = 3) -> str:
        """检索并格式化为可注入 prompt 的文本；无记忆时返回空字符串"""
        memories = self.search(query, top_k)
        if not memories:
            return ""
        return "\n".join(
            f"- [{m.get('category', 'fact')}] {m.get('content', '')}（来自 {m.get('source_agent', 'unknown')}）"
            for m in memories
        )

    def list_recent(self, limit: int = 10) -> list:
        """列出最近的记忆；服务不可用时返回 []"""
        result = self._call_tool("list_memories", {
            "user_id": self.user_id, "limit": limit,
        }, timeout=10, retries=1)
        if result and result.get("status") == "success":
            return result.get("data", [])
        return []

    def clear(self) -> bool:
        """清空当前用户的全部共享记忆"""
        result = self._call_tool("clear_memories", {"user_id": self.user_id})
        return bool(result and result.get("status") == "success")


def parse_agent_payload(content) -> dict:
    """
    解析主助手发来的 A2A 消息内容，兼容新旧两种格式

    参数：
        content: task.message["content"]，通常为 {"text": "...", "type": "text"}

    返回：
        {"query": str, "history": str, "user_id": int|None, "shared_memory": str}
        旧格式纯文本时 user_id 为 None（子代理据此不启用记忆工具）
    """
    if isinstance(content, dict):
        text = content.get("text", "")
    else:
        text = str(content or "")

    try:
        data = json.loads(text)
        if isinstance(data, dict) and "query" in data:
            user_id = data.get("user_id")
            return {
                "query": data.get("query", ""),
                "history": data.get("history", ""),
                "user_id": int(user_id) if user_id is not None else None,
                "shared_memory": data.get("shared_memory", ""),
            }
    except (ValueError, TypeError):
        pass
    return {"query": text, "history": "", "user_id": None, "shared_memory": ""}


def build_agent_input(payload: dict) -> str:
    """把载荷组装为子代理 Agent 的 human 输入（长期记忆 + 历史 + 当前请求）"""
    parts = []
    if payload.get("shared_memory"):
        parts.append(f"[用户长期记忆（跨会话积累，供参考）]\n{payload['shared_memory']}")
    if payload.get("history"):
        parts.append(f"[对话历史]\n{payload['history']}")
    parts.append(f"[当前请求]\n{payload.get('query', '')}")
    return "\n\n".join(parts)


# 子代理系统提示词中追加的记忆工具使用说明
MEMORY_TOOL_PROMPT = """

## 长期记忆工具
- recall_memory(query, top_k): 语义检索当前用户的长期记忆（偏好/事实/计划）。
  当用户提到"按老样子"、"照旧"、"我的偏好"或请求中缺少偏好类信息时，先调用它。
- remember_fact(content, category): 当用户明确表达持久性偏好或事实时（如"我只坐二等座"、
  "我常从北京出发"），调用它保存。content 写成一句独立完整的话（如"用户偏好二等座"），
  category 取 preference(偏好)/fact(事实)/plan(计划)。不要保存一次性查询参数。
- 记忆工具不可用时忽略本节，正常完成查询。"""


def create_memory_tools(user_id: int, source_agent: str) -> list:
    """
    为子代理创建绑定 user_id 的 LangChain 记忆工具

    安全要点：user_id 在服务端闭包中注入，不暴露给 LLM，
    LLM 无法通过伪造参数读写其他用户的记忆。
    """
    from langchain_core.tools import BaseTool
    from pydantic import BaseModel, Field

    client = SharedMemoryClient(user_id=user_id, source_agent=source_agent)

    class RecallInput(BaseModel):
        query: str = Field(..., description="检索描述，如'座位偏好'、'出发城市'")
        top_k: int = Field(3, description="返回条数，默认3")

    class RecallMemoryTool(BaseTool):
        name: str = "recall_memory"
        description: str = "语义检索当前用户的长期记忆（偏好/事实/计划），返回最相关的若干条"
        args_schema: type = RecallInput

        def _run(self, query: str, top_k: int = 3):
            text = client.search_text(query, top_k)
            return text if text else "暂无相关长期记忆"

    class RememberInput(BaseModel):
        content: str = Field(..., description="记忆内容，一句独立完整的话，如'用户偏好靠窗座位'")
        category: str = Field("fact", description="类别：preference偏好/fact事实/plan计划")

    class RememberFactTool(BaseTool):
        name: str = "remember_fact"
        description: str = "保存当前用户的一条长期记忆（跨会话、跨Agent共享），仅在用户明确表达持久偏好或事实时使用"
        args_schema: type = RememberInput

        def _run(self, content: str, category: str = "fact"):
            ok = client.save(content, category)
            return "记忆已保存" if ok else "记忆保存失败（记忆服务暂不可用），不影响本次任务"

    return [RecallMemoryTool(), RememberFactTool()]