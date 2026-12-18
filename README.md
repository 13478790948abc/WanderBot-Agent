# WanderBot（SmartVoyage）— 智能旅行助手

基于 LangChain / LangGraph 的多 Agent 旅行助手：通过 **MCP** 工具服务与 **A2A** 协议串联天气、票务、行程规划三大领域 Agent，支持用户注册登录（JWT）、SSE 流式对话、旅行团 RAG 检索与跨 Agent 共享长期记忆。

## 架构

```
前端 static/index.html
        │
api_server.py (FastAPI, :8080)  ── 注册/登录(JWT) + SSE 聊天
        │
chat_service.py  ── 意图路由 + LangGraph 编排
        │  A2A 协议
        ├── a2a_server/weather_server.py  (:5005) ─┐
        ├── a2a_server/ticket_server.py   (:5006) ─┤  MCP 调用
        └── a2a_server/trip_server.py     (:5007) ─┘
                │
        mcp_server/
        ├── mcp_ticket_server.py   (:8001)  火车/机票/演唱会票务
        ├── mcp_weather_server.py  (:8002)  和风天气
        ├── mcp_trip_server.py     (:8003)  跟团游/租车/保险（Milvus RAG）
        └── mcp_memory_server.py   (:8004)  共享长期记忆（按 user_id 隔离）
```

外部依赖：MySQL（`travel_rag` 库）、Milvus（`tour_groups` / `shared_memories` 集合）、阿里云 DashScope（qwen-plus + text-embedding）、和风天气 API。

## 快速开始

1. **安装依赖**：Python ≥ 3.14，`uv sync`（或 `pip install -r requirements.txt`，见上层目录）
2. **启动外部服务**：MySQL、Milvus（Docker 部署）
3. **创建 `config.py`**（含本地凭据，未提交）：设置 MySQL 密码、和风天气 key 等，`DASHSCOPE_API_KEY` 通过环境变量提供
4. **初始化数据**：
   ```bash
   python init_db.py                  # 建表
   python setup_milvus.py             # Milvus 集合
   python init_milvus_tour_groups.py  # 旅行团 RAG 数据
   ```
5. **依次启动服务**：先启动 4 个 MCP server 和 3 个 A2A server，最后 `python api_server.py`
6. 浏览器打开 `http://127.0.0.1:8080`

## 说明

- `config.py` 被 `.gitignore` 排除（含数据库密码与天气 API key），clone 后需自行创建，字段参考各 server 中 `conf.xxx` 的引用
- `tests/` 为各服务的集成测试，需相应服务已启动
