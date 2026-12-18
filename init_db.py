"""
需求：初始化/升级 WanderBot 数据库表结构（幂等脚本，可重复执行）

功能：
1. 创建认证与会话相关表（users / conversations / chat_messages），已存在则跳过
2. 为记忆相关表（short_term_messages / query_history / user_profiles）添加 user_id 字段，
   实现记忆数据按用户隔离
3. 将升级前遗留的无主记忆数据归属到唯一已有用户（仅当系统中只有一个用户时）

用法：
    python init_db.py
"""
import mysql.connector
from config import Config

conf = Config()


def get_conn():
    return mysql.connector.connect(
        host=conf.host, user=conf.user,
        password=conf.password, database=conf.database
    )


def table_exists(cur, table):
    cur.execute(
        "SELECT COUNT(*) FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
        (conf.database, table)
    )
    return cur.fetchone()[0] > 0


def column_exists(cur, table, column):
    cur.execute(
        "SELECT COUNT(*) FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND COLUMN_NAME = %s",
        (conf.database, table, column)
    )
    return cur.fetchone()[0] > 0


def index_exists(cur, table, index):
    cur.execute(
        "SELECT COUNT(*) FROM information_schema.STATISTICS "
        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND INDEX_NAME = %s",
        (conf.database, table, index)
    )
    return cur.fetchone()[0] > 0


# ========== 建表 SQL（全新安装时使用） ==========

CREATE_USERS = """
CREATE TABLE IF NOT EXISTS users (
    id INT NOT NULL AUTO_INCREMENT,
    username VARCHAR(50) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    nickname VARCHAR(100) DEFAULT '',
    created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

CREATE_CONVERSATIONS = """
CREATE TABLE IF NOT EXISTS conversations (
    id INT NOT NULL AUTO_INCREMENT,
    user_id INT NOT NULL,
    title VARCHAR(200) DEFAULT '新对话',
    created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY user_id (user_id),
    CONSTRAINT fk_conv_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

CREATE_CHAT_MESSAGES = """
CREATE TABLE IF NOT EXISTS chat_messages (
    id INT NOT NULL AUTO_INCREMENT,
    conversation_id INT NOT NULL,
    role VARCHAR(20) NOT NULL,
    content TEXT NOT NULL,
    tool_calls TEXT,
    created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY conversation_id (conversation_id),
    CONSTRAINT fk_msg_conv FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

CREATE_SHORT_TERM = """
CREATE TABLE IF NOT EXISTS short_term_messages (
    id INT NOT NULL AUTO_INCREMENT,
    user_id INT NOT NULL DEFAULT 0 COMMENT '所属用户',
    role VARCHAR(10) NOT NULL COMMENT '消息角色：user 或 assistant',
    content TEXT NOT NULL COMMENT '消息内容',
    message_time VARCHAR(10) NOT NULL COMMENT '时间 HH:MM:SS',
    message_order INT NOT NULL COMMENT '消息顺序',
    updated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_user_id (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='短期对话（按用户隔离）'
"""

CREATE_QUERY_HISTORY = """
CREATE TABLE IF NOT EXISTS query_history (
    id INT NOT NULL AUTO_INCREMENT,
    user_id INT NOT NULL DEFAULT 0 COMMENT '所属用户',
    intent_type VARCHAR(30) NOT NULL COMMENT '意图类型：weather/flight/train等',
    query_content TEXT NOT NULL COMMENT '查询内容JSON',
    query_time DATETIME NOT NULL COMMENT '查询时间',
    PRIMARY KEY (id),
    KEY idx_time (query_time),
    KEY idx_user_id (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='查询历史（按用户隔离）'
"""

CREATE_USER_PROFILES = """
CREATE TABLE IF NOT EXISTS user_profiles (
    user_id INT NOT NULL DEFAULT 0 COMMENT '所属用户',
    profile_key VARCHAR(50) NOT NULL COMMENT '偏好键名',
    profile_value VARCHAR(200) NOT NULL COMMENT '偏好值',
    updated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, profile_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户偏好（按用户隔离）'
"""


def migrate():
    conn = get_conn()
    cur = conn.cursor()
    try:
        # 1. 认证与会话表（已存在则跳过）
        for name, sql in [("users", CREATE_USERS),
                          ("conversations", CREATE_CONVERSATIONS),
                          ("chat_messages", CREATE_CHAT_MESSAGES)]:
            cur.execute(sql)
            print(f"[OK] 表 {name} 就绪")

        # 2. 记忆表：不存在则按新结构创建
        for name, sql in [("short_term_messages", CREATE_SHORT_TERM),
                          ("query_history", CREATE_QUERY_HISTORY),
                          ("user_profiles", CREATE_USER_PROFILES)]:
            if not table_exists(cur, name):
                cur.execute(sql)
                print(f"[OK] 表 {name} 已创建（含 user_id）")

        # 3. 旧表升级：添加 user_id 字段和索引
        for table in ("short_term_messages", "query_history"):
            if not column_exists(cur, table, "user_id"):
                cur.execute(f"ALTER TABLE {table} ADD COLUMN user_id INT NOT NULL DEFAULT 0 COMMENT '所属用户'")
                print(f"[OK] {table} 已添加 user_id 字段")
            if not index_exists(cur, table, "idx_user_id"):
                cur.execute(f"ALTER TABLE {table} ADD INDEX idx_user_id (user_id)")
                print(f"[OK] {table} 已添加 idx_user_id 索引")

        # user_profiles：添加 user_id 并把主键改为 (user_id, profile_key)
        if not column_exists(cur, "user_profiles", "user_id"):
            cur.execute("ALTER TABLE user_profiles ADD COLUMN user_id INT NOT NULL DEFAULT 0 COMMENT '所属用户' FIRST")
            cur.execute("ALTER TABLE user_profiles DROP PRIMARY KEY, ADD PRIMARY KEY (user_id, profile_key)")
            print("[OK] user_profiles 已添加 user_id 字段，主键改为 (user_id, profile_key)")

        # 4. 遗留数据归属：系统中只有一个用户时，把无主记忆数据归到该用户名下
        cur.execute("SELECT id FROM users")
        users = [r[0] for r in cur.fetchall()]
        if len(users) == 1:
            uid = users[0]
            for table in ("short_term_messages", "query_history", "user_profiles"):
                cur.execute(f"UPDATE {table} SET user_id = %s WHERE user_id = 0", (uid,))
                if cur.rowcount > 0:
                    print(f"[OK] {table} 中 {cur.rowcount} 条遗留数据已归属到用户 {uid}")

        conn.commit()
        print("\n数据库初始化/升级完成")
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    migrate()
