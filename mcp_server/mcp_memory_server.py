# ============================================================
# MCP 全局共享记忆服务模块
# 功能：为所有 Agent（主助手 + 天气/票务/行程子代理）提供统一的长期记忆读写接口
# 存储：Milvus 向量集合 shared_memories（Qwen Embedding，COSINE 语义检索）
# 隔离：所有读写强制携带 user_id，记忆按用户隔离、跨 Agent 共享
# 启动命令：python mcp_server/mcp_memory_server.py
# 访问地址：http://127.0.0.1:8004/mcp
#
# 架构图：
#
#   主助手 ChatService ──┐
#   WeatherQueryAssistant ─┤   JSON-RPC 2.0 (tools/call)
#   TicketAssistant ─────┼──────────────────────────┐
#   TripAssistant ───────┘                          ▼
#                              ┌─────────────────────────────────┐
#                              │  Memory MCP Server (端口 8004)   │
#                              │  FastMCP("MemoryTools")          │
#                              │                                 │
#                              │  save_memory   ── 保存长期记忆    │
#                              │  search_memory ── 语义检索记忆    │
#                              │  list_memories ── 列出最近记忆    │
#                              │  delete_memory ── 删除单条记忆    │
#                              │  clear_memories── 清空用户记忆    │
#                              └───────────────┬─────────────────┘
#                                              │
#                              ┌───────────────▼─────────────────┐
#                              │  SharedMemoryService             │
#                              │  ① Qwen Embedding API 文本→向量   │
#                              │  ② Milvus 集合 shared_memories    │
#                              │     所有操作带 user_id == X 过滤   │
#                              │  ③ 语义去重：相似度>阈值视为重复    │
#                              └─────────────────────────────────┘
#
# 安全设计：
#   - user_id 强制转 int，杜绝表达式注入
#   - memory_id 白名单校验（仅字母数字连字符），删除前先校验归属，
#     用户B无法删除用户A的记忆（返回 not_found）
#   - Milvus 不可用时工具返回 {"status": "error"}，不影响其他服务
# ============================================================

import json
import re
import uuid
from datetime import datetime

import pytz
import requests as http_requests
import uvicorn
from pymilvus import connections, Collection, FieldSchema, CollectionSchema, DataType, utility
from python_a2a import FastMCP, create_fastapi_app

import os
import sys
# 将项目根目录加入 sys.path，使导入不依赖项目文件夹名称
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import Config
from create_logger import logger

conf = Config()

# memory_id 白名单：uuid hex，防止拼接 Milvus 表达式时注入
_MEMORY_ID_PATTERN = re.compile(r'^[a-zA-Z0-9-]{1,64}$')


def get_embedding(text: str) -> list:
    """调用 Qwen Embedding API 生成文本向量（与 setup_milvus.py 保持一致）"""
    headers = {
        "Authorization": f"Bearer {conf.api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "text-embedding-v4",
        "input": [text],
        "dimensions": conf.embedding_dim
    }
    response = http_requests.post(conf.embedding_url, headers=headers, json=payload, timeout=30)
    response.raise_for_status()
    return response.json()["data"][0]["embedding"]


class SharedMemoryService:
    """
    共享记忆服务类：负责 Milvus 集合管理与记忆的增删查

    集合 Schema：
        memory_id    VARCHAR  主键（uuid）
        user_id      INT64    所属用户（所有操作的隔离边界）
        content      VARCHAR  记忆内容（如"用户偏好靠窗座位"）
        category     VARCHAR  类别：preference(偏好) / fact(事实) / plan(计划)
        source_agent VARCHAR  写入来源（WanderBot / TicketAssistant / ...）
        created_at   VARCHAR  写入时间（北京时间）
        embedding    FLOAT_VECTOR  内容向量（COSINE）
    """

    def __init__(self):
        self.collection = None
        self._available = False
        try:
            connections.connect(alias="default", host=conf.milvus_host, port=conf.milvus_port)
            self._ensure_collection()
            self._available = True
            logger.info(f"共享记忆服务初始化成功: collection={conf.shared_memory_collection}")
        except Exception as e:
            # Milvus 未启动时不阻塞服务启动，工具调用返回 error 状态
            logger.error(f"共享记忆服务初始化失败（Milvus 不可用？）: {e}")

    def _ensure_collection(self):
        """幂等地创建集合、索引并加载到内存"""
        name = conf.shared_memory_collection
        if utility.has_collection(name):
            self.collection = Collection(name)
        else:
            fields = [
                FieldSchema(name="memory_id", dtype=DataType.VARCHAR, is_primary=True, max_length=64),
                FieldSchema(name="user_id", dtype=DataType.INT64),
                FieldSchema(name="content", dtype=DataType.VARCHAR, max_length=2048),
                FieldSchema(name="category", dtype=DataType.VARCHAR, max_length=32),
                FieldSchema(name="source_agent", dtype=DataType.VARCHAR, max_length=64),
                FieldSchema(name="created_at", dtype=DataType.VARCHAR, max_length=32),
                FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=conf.embedding_dim),
            ]
            schema = CollectionSchema(fields=fields, description="跨Agent共享长期记忆（按user_id隔离）")
            self.collection = Collection(name=name, schema=schema)
            self.collection.create_index(
                field_name="embedding",
                index_params={"index_type": "IVF_FLAT", "metric_type": "COSINE", "params": {"nlist": 128}},
            )
            logger.info(f"已创建共享记忆集合: {name}")
        self.collection.load()

    def _check_available(self):
        if not self._available or self.collection is None:
            # 懒重连：启动时 Milvus 未就绪的情况下，恢复后首次调用自动重连
            try:
                connections.connect(alias="default", host=conf.milvus_host, port=conf.milvus_port)
                self._ensure_collection()
                self._available = True
                logger.info("共享记忆存储重连成功")
            except Exception as e:
                raise RuntimeError(f"共享记忆存储不可用（请确认 Milvus 已启动）: {e}")

    @staticmethod
    def _uid(user_id) -> int:
        """强制转 int，作为 Milvus 表达式中的隔离条件，杜绝注入"""
        return int(user_id)

    def save_memory(self, user_id: int, content: str, category: str, source_agent: str) -> dict:
        """保存一条长期记忆，写入前做语义去重"""
        self._check_available()
        uid = self._uid(user_id)
        content = (content or "").strip()
        if not content:
            return {"status": "error", "message": "记忆内容不能为空"}
        if len(content) > 1000:
            return {"status": "error", "message": "记忆内容过长（上限1000字符）"}
        if category not in ("preference", "fact", "plan"):
            category = "fact"

        embedding = get_embedding(content)

        # 语义去重：同一用户下已有高度相似的记忆则跳过，避免记忆无限膨胀
        hits = self.collection.search(
            data=[embedding],
            anns_field="embedding",
            param={"metric_type": "COSINE", "params": {"nprobe": 16}},
            limit=1,
            expr=f"user_id == {uid}",
            output_fields=["content"],
            consistency_level="Strong",  # 强一致：刚写入/删除的数据立即可见
        )
        if hits and len(hits[0]) > 0 and hits[0][0].distance >= conf.memory_dedup_threshold:
            return {"status": "duplicate", "message": "已存在语义相同的记忆，跳过保存",
                    "existing": hits[0][0].entity.get("content")}

        memory_id = uuid.uuid4().hex
        now = datetime.now(pytz.timezone('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S')
        self.collection.insert([
            [memory_id], [uid], [content], [category], [source_agent or "unknown"], [now], [embedding],
        ])
        self.collection.flush()
        logger.info(f"保存共享记忆: user={uid}, agent={source_agent}, content={content[:50]}")
        return {"status": "success", "memory_id": memory_id}

    def search_memory(self, user_id: int, query: str, top_k: int) -> dict:
        """语义检索当前用户最相关的长期记忆"""
        self._check_available()
        uid = self._uid(user_id)
        if not (query or "").strip():
            return {"status": "error", "message": "查询内容不能为空"}
        top_k = max(1, min(int(top_k), 10))

        embedding = get_embedding(query)
        hits = self.collection.search(
            data=[embedding],
            anns_field="embedding",
            param={"metric_type": "COSINE", "params": {"nprobe": 16}},
            limit=top_k,
            expr=f"user_id == {uid}",
            output_fields=["memory_id", "content", "category", "source_agent", "created_at"],
            consistency_level="Strong",
        )
        memories = []
        if hits:
            for hit in hits[0]:
                memories.append({
                    "memory_id": hit.entity.get("memory_id"),
                    "content": hit.entity.get("content"),
                    "category": hit.entity.get("category"),
                    "source_agent": hit.entity.get("source_agent"),
                    "created_at": hit.entity.get("created_at"),
                    "score": round(float(hit.distance), 4),
                })
        return {"status": "success", "data": memories}

    def list_memories(self, user_id: int, limit: int) -> dict:
        """列出当前用户最近的记忆（按写入时间倒序）"""
        self._check_available()
        uid = self._uid(user_id)
        limit = max(1, min(int(limit), 50))
        rows = self.collection.query(
            expr=f"user_id == {uid}",
            output_fields=["memory_id", "content", "category", "source_agent", "created_at"],
            limit=limit,
            consistency_level="Strong",
        )
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return {"status": "success", "data": rows}

    def delete_memory(self, user_id: int, memory_id: str) -> dict:
        """删除单条记忆：先校验归属，跨用户删除返回 not_found"""
        self._check_available()
        uid = self._uid(user_id)
        if not _MEMORY_ID_PATTERN.match(memory_id or ""):
            return {"status": "error", "message": "非法的 memory_id"}
        # 归属校验：memory_id 必须属于当前用户
        owned = self.collection.query(
            expr=f'memory_id == "{memory_id}" and user_id == {uid}',
            output_fields=["memory_id"],
            limit=1,
            consistency_level="Strong",
        )
        if not owned:
            return {"status": "not_found", "message": "记忆不存在或不属于当前用户"}
        self.collection.delete(expr=f'memory_id == "{memory_id}" and user_id == {uid}')
        return {"status": "success", "message": "记忆已删除"}

    def clear_memories(self, user_id: int) -> dict:
        """清空当前用户的全部共享记忆（不影响其他用户）"""
        self._check_available()
        uid = self._uid(user_id)
        self.collection.delete(expr=f"user_id == {uid}")
        logger.info(f"清空共享记忆: user={uid}")
        return {"status": "success", "message": "已清空当前用户的共享记忆"}


def create_memory_mcp_server():
    """创建并启动共享记忆 MCP 服务器（端口 8004）"""
    memory_mcp = FastMCP(name="MemoryTools")
    service = SharedMemoryService()

    def _safe(fn, *args, **kwargs) -> str:
        """统一异常兜底：任何失败都返回 JSON error，不抛异常给调用方"""
        try:
            result = fn(*args, **kwargs)
        except Exception as e:
            logger.error(f"共享记忆工具执行失败: {e}")
            result = {"status": "error", "message": str(e)}
        return json.dumps(result, ensure_ascii=False)

    @memory_mcp.tool(
        name="save_memory",
        description="保存一条用户长期记忆（跨会话、跨Agent共享）。参数：user_id(用户ID，整数), content(记忆内容，一句独立完整的话，如'用户偏好靠窗座位'), category(类别：preference偏好/fact事实/plan计划), source_agent(写入来源Agent名称)"
    )
    def save_memory(user_id: int, content: str, category: str = "fact", source_agent: str = "unknown") -> str:
        return _safe(service.save_memory, user_id, content, category, source_agent)

    @memory_mcp.tool(
        name="search_memory",
        description="语义检索用户的长期记忆，返回最相关的若干条。参数：user_id(用户ID，整数), query(检索描述，如'座位偏好'), top_k(返回条数，默认3)"
    )
    def search_memory(user_id: int, query: str, top_k: int = 3) -> str:
        return _safe(service.search_memory, user_id, query, top_k)

    @memory_mcp.tool(
        name="list_memories",
        description="列出用户最近的长期记忆（按时间倒序）。参数：user_id(用户ID，整数), limit(返回条数，默认10)"
    )
    def list_memories(user_id: int, limit: int = 10) -> str:
        return _safe(service.list_memories, user_id, limit)

    @memory_mcp.tool(
        name="delete_memory",
        description="删除用户的一条长期记忆（仅限本人记忆）。参数：user_id(用户ID，整数), memory_id(记忆ID)"
    )
    def delete_memory(user_id: int, memory_id: str) -> str:
        return _safe(service.delete_memory, user_id, memory_id)

    @memory_mcp.tool(
        name="clear_memories",
        description="清空用户的全部长期记忆（仅限本人记忆）。参数：user_id(用户ID，整数)"
    )
    def clear_memories(user_id: int) -> str:
        return _safe(service.clear_memories, user_id)

    logger.info("=== 共享记忆MCP服务器信息 ===")
    logger.info(f"名称: {memory_mcp.name}")
    print("服务器已启动，请访问 http://127.0.0.1:8004/mcp")
    app = create_fastapi_app(memory_mcp)
    uvicorn.run(app, host="0.0.0.0", port=8004)


if __name__ == '__main__':
    create_memory_mcp_server()