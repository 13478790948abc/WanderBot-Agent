"""
需求：WanderBot FastAPI后端服务器，提供REST API接口
功能：用户认证、会话管理、流式对话
"""
import asyncio
import json
import os
import sys
import bcrypt
import jwt
from datetime import datetime, timedelta
from typing import Optional

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
import uvicorn
import mysql.connector

from chat_service import ChatService
from config import Config

app = FastAPI(title="WanderBot API", description="基于A2A的旅行智能助手")
conf = Config()

# JWT 密钥
JWT_SECRET = "wanderbot_jwt_secret_key_2026_secure"
JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_HOURS = 24

# 为每个用户维护独立的 ChatService 实例
user_chat_services = {}
# 每个用户一把锁：同一用户的并发对话请求串行执行，
# 防止两个会话同时修改共享的短期记忆导致上下文串台
user_chat_locks = {}

def get_user_chat_service(user_id: int) -> ChatService:
    """获取或创建用户的专属 ChatService 实例（记忆数据按 user_id 隔离）"""
    if user_id not in user_chat_services:
        # 为每个用户创建独立的 ChatService 实例
        user_chat_services[user_id] = ChatService(user_id=user_id)
    return user_chat_services[user_id]


def get_user_chat_lock(user_id: int) -> asyncio.Lock:
    """获取用户的对话锁（不同用户之间互不阻塞）"""
    if user_id not in user_chat_locks:
        user_chat_locks[user_id] = asyncio.Lock()
    return user_chat_locks[user_id]


# ========== 数据模型 ==========

class RegisterRequest(BaseModel):
    username: str
    password: str
    nickname: str = ""


class LoginRequest(BaseModel):
    username: str
    password: str


class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[int] = None


class ProfileRequest(BaseModel):
    profile: dict


# ========== 辅助函数 ==========

def get_db_connection():
    """获取数据库连接"""
    return mysql.connector.connect(
        host=conf.host,
        user=conf.user,
        password=conf.password,
        database=conf.database
    )


def hash_password(password: str) -> str:
    """密码哈希"""
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')


def verify_password(password: str, hashed: str) -> bool:
    """验证密码"""
    return bcrypt.checkpw(password.encode('utf-8'), hashed.encode('utf-8'))


def create_jwt_token(user_id: int, username: str) -> str:
    """创建JWT token"""
    payload = {
        "user_id": user_id,
        "username": username,
        "exp": datetime.utcnow() + timedelta(hours=JWT_EXPIRATION_HOURS)
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def verify_jwt_token(token: str) -> dict:
    """验证JWT token"""
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token已过期")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="无效的Token")


def get_current_user(request: Request) -> dict:
    """从请求中获取当前用户"""
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="未提供认证Token")
    token = auth_header.split(" ")[1]
    return verify_jwt_token(token)


# ========== 静态文件 ==========

@app.get("/")
async def index():
    """返回前端页面"""
    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
    return FileResponse(os.path.join(static_dir, "index.html"))


# ========== 认证 API ==========

@app.post("/api/auth/register")
async def register(request: RegisterRequest):
    """用户注册"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        # 检查用户名是否已存在
        cursor.execute("SELECT id FROM users WHERE username = %s", (request.username,))
        if cursor.fetchone():
            raise HTTPException(status_code=400, detail="用户名已存在")

        # 创建用户
        hashed = hash_password(request.password)
        cursor.execute(
            "INSERT INTO users (username, password_hash, nickname) VALUES (%s, %s, %s)",
            (request.username, hashed, request.nickname or request.username)
        )
        conn.commit()
        user_id = cursor.lastrowid

        # 创建JWT token
        token = create_jwt_token(user_id, request.username)

        return {
            "status": "success",
            "data": {
                "user_id": user_id,
                "username": request.username,
                "nickname": request.nickname or request.username,
                "token": token
            }
        }
    finally:
        cursor.close()
        conn.close()


@app.post("/api/auth/login")
async def login(request: LoginRequest):
    """用户登录"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT id, username, password_hash, nickname FROM users WHERE username = %s",
            (request.username,)
        )
        user = cursor.fetchone()

        if not user or not verify_password(request.password, user['password_hash']):
            raise HTTPException(status_code=401, detail="用户名或密码错误")

        # 创建JWT token
        token = create_jwt_token(user['id'], user['username'])

        return {
            "status": "success",
            "data": {
                "user_id": user['id'],
                "username": user['username'],
                "nickname": user['nickname'],
                "token": token
            }
        }
    finally:
        cursor.close()
        conn.close()


@app.get("/api/auth/me")
async def get_me(user: dict = Depends(get_current_user)):
    """获取当前用户信息"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT id, username, nickname FROM users WHERE id = %s",
            (user['user_id'],)
        )
        user_data = cursor.fetchone()
        if not user_data:
            raise HTTPException(status_code=404, detail="用户不存在")
        return {"status": "success", "data": user_data}
    finally:
        cursor.close()
        conn.close()


# ========== 会话管理 API ==========

@app.get("/api/conversations")
async def list_conversations(user: dict = Depends(get_current_user)):
    """获取用户的会话列表"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            """SELECT id, title, created_at, updated_at
               FROM conversations
               WHERE user_id = %s
               ORDER BY updated_at DESC""",
            (user['user_id'],)
        )
        conversations = cursor.fetchall()
        return {"status": "success", "data": conversations}
    finally:
        cursor.close()
        conn.close()


@app.post("/api/conversations")
async def create_conversation(user: dict = Depends(get_current_user)):
    """创建新会话"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            "INSERT INTO conversations (user_id, title) VALUES (%s, %s)",
            (user['user_id'], "新对话")
        )
        conn.commit()
        conv_id = cursor.lastrowid

        cursor.execute(
            "SELECT id, title, created_at, updated_at FROM conversations WHERE id = %s",
            (conv_id,)
        )
        conv = cursor.fetchone()

        return {"status": "success", "data": conv}
    finally:
        cursor.close()
        conn.close()


@app.delete("/api/conversations/{conv_id}")
async def delete_conversation(conv_id: int, user: dict = Depends(get_current_user)):
    """删除会话"""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        # 验证会话属于当前用户
        cursor.execute(
            "SELECT user_id FROM conversations WHERE id = %s",
            (conv_id,)
        )
        result = cursor.fetchone()
        if not result or result[0] != user['user_id']:
            raise HTTPException(status_code=404, detail="会话不存在")

        # 先删除会话下的消息，再删除会话
        cursor.execute("DELETE FROM chat_messages WHERE conversation_id = %s", (conv_id,))
        cursor.execute("DELETE FROM conversations WHERE id = %s", (conv_id,))
        conn.commit()

        return {"status": "success", "message": "会话已删除"}
    finally:
        cursor.close()
        conn.close()


@app.get("/api/conversations/{conv_id}/messages")
async def get_conversation_messages(conv_id: int, user: dict = Depends(get_current_user)):
    """获取会话的消息列表"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        # 验证会话属于当前用户
        cursor.execute(
            "SELECT user_id FROM conversations WHERE id = %s",
            (conv_id,)
        )
        result = cursor.fetchone()
        if not result or result['user_id'] != user['user_id']:
            raise HTTPException(status_code=404, detail="会话不存在")

        # 获取消息
        cursor.execute(
            """SELECT id, role, content, created_at
               FROM chat_messages
               WHERE conversation_id = %s
               ORDER BY created_at ASC""",
            (conv_id,)
        )
        messages = cursor.fetchall()

        return {"status": "success", "data": messages}
    finally:
        cursor.close()
        conn.close()


@app.put("/api/conversations/{conv_id}/title")
async def update_conversation_title(conv_id: int, request: Request, user: dict = Depends(get_current_user)):
    """更新会话标题"""
    body = await request.json()
    title = body.get("title", "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="标题不能为空")

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        # 验证会话属于当前用户
        cursor.execute(
            "SELECT user_id FROM conversations WHERE id = %s",
            (conv_id,)
        )
        result = cursor.fetchone()
        if not result or result[0] != user['user_id']:
            raise HTTPException(status_code=404, detail="会话不存在")

        cursor.execute(
            "UPDATE conversations SET title = %s WHERE id = %s",
            (title, conv_id)
        )
        conn.commit()

        return {"status": "success", "message": "标题已更新"}
    finally:
        cursor.close()
        conn.close()


# ========== 对话 API ==========

async def sse_generator(message: str, user_id: int, conversation_id: int):
    """SSE 生成器，逐字流式返回回复

    同一用户的请求通过 user_chat_lock 串行执行：
    ChatService 的短期记忆是用户级共享状态，若两个会话的请求并发交错，
    后一个请求加载的上下文会覆盖前一个正在使用的上下文（串台）。
    加锁后每个请求独占"加载上下文 → 推理 → 写回记忆"的完整过程。
    不同用户持有不同的锁，互不阻塞。
    """
    # 获取当前用户的专属 ChatService（记忆按用户隔离）
    chat_service = get_user_chat_service(user_id)

    async with get_user_chat_lock(user_id):
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        try:
            # 只加载当前会话的最近消息作为上下文（不混入其他会话/其他用户的历史）
            cursor.execute(
                """SELECT role, content, created_at FROM chat_messages
                   WHERE conversation_id = %s
                   ORDER BY id DESC LIMIT %s""",
                (conversation_id, chat_service.memory.short_term_limit)
            )
            history_rows = cursor.fetchall()
            history_rows.reverse()  # 转为时间正序
            chat_service.load_conversation_history([
                {
                    "role": row["role"],
                    "content": row["content"],
                    "timestamp": row["created_at"].strftime('%H:%M:%S') if row["created_at"] else ""
                }
                for row in history_rows
            ])

            # 保存用户消息到数据库
            cursor.execute(
                "INSERT INTO chat_messages (conversation_id, role, content) VALUES (%s, %s, %s)",
                (conversation_id, "user", message)
            )
            conn.commit()

            # 更新会话标题（如果是第一条消息）
            cursor.execute(
                "SELECT COUNT(*) as cnt FROM chat_messages WHERE conversation_id = %s AND role = 'user'",
                (conversation_id,)
            )
            msg_count = cursor.fetchone()['cnt']
            if msg_count == 1:
                # 用消息前20个字符作为标题
                title = message[:20] + ("..." if len(message) > 20 else "")
                cursor.execute(
                    "UPDATE conversations SET title = %s WHERE id = %s",
                    (title, conversation_id)
                )
                conn.commit()
                # 发送标题更新事件
                yield f"data: {json.dumps({'type': 'title_update', 'title': title}, ensure_ascii=False)}\n\n"

            # 流式获取回复
            full_response = ""
            async for chunk in chat_service.chat_stream(message):
                full_response += chunk
                yield f"data: {json.dumps({'chunk': chunk}, ensure_ascii=False)}\n\n"

            # 保存助手回复到数据库
            if full_response:
                cursor.execute(
                    "INSERT INTO chat_messages (conversation_id, role, content) VALUES (%s, %s, %s)",
                    (conversation_id, "assistant", full_response)
                )
                conn.commit()

            # 发送结束标记
            yield "data: [DONE]\n\n"

        finally:
            cursor.close()
            conn.close()


@app.post("/api/chat/stream")
async def chat_stream(request: ChatRequest, user: dict = Depends(get_current_user)):
    """发送消息，流式获取回复（SSE）"""
    conversation_id = request.conversation_id

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        if not conversation_id:
            # 如果没有提供conversation_id，创建新会话
            cursor.execute(
                "INSERT INTO conversations (user_id, title) VALUES (%s, %s)",
                (user['user_id'], "新对话")
            )
            conn.commit()
            conversation_id = cursor.lastrowid
        else:
            # 验证会话属于当前用户，防止越权写入他人会话
            cursor.execute(
                "SELECT user_id FROM conversations WHERE id = %s",
                (conversation_id,)
            )
            result = cursor.fetchone()
            if not result or result['user_id'] != user['user_id']:
                raise HTTPException(status_code=404, detail="会话不存在")
    finally:
        cursor.close()
        conn.close()

    return StreamingResponse(
        sse_generator(request.message, user['user_id'], conversation_id),
        media_type="text/event-stream"
    )


# ========== 记忆和代理 API ==========

@app.get("/api/memory")
async def get_memory(user: dict = Depends(get_current_user)):
    """获取当前用户的记忆状态"""
    service = get_user_chat_service(user['user_id'])
    return {"status": "success", "data": service.get_memory_state()}


@app.post("/api/memory/clear")
async def clear_memory(user: dict = Depends(get_current_user)):
    """清空当前用户的记忆（不影响其他用户）"""
    service = get_user_chat_service(user['user_id'])
    service.clear_memory()
    return {"status": "success", "message": "记忆已清空"}


@app.post("/api/memory/profile")
async def update_profile(request: ProfileRequest, user: dict = Depends(get_current_user)):
    """更新当前用户的偏好"""
    service = get_user_chat_service(user['user_id'])
    service.update_user_profile(request.profile)
    return {"status": "success", "message": "用户偏好已更新"}


@app.get("/api/agents")
async def get_agents(user: dict = Depends(get_current_user)):
    """获取代理卡片信息"""
    service = get_user_chat_service(user['user_id'])
    return {"status": "success", "data": service.get_agent_cards()}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8080, log_level="info")
