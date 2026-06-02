import json
import redis

# Redis 连接，避免每次请求都新建连接）
pool = redis.ConnectionPool(
    host='localhost',
    port=6379,
    db=0,
    decode_responses=True  # 自动将 bytes 解码为 str
)

r = redis.Redis(connection_pool=pool)


# ============ 用户信息缓存 ============

def get_cached_user(username: str) -> dict | None:
    """从缓存获取用户信息"""
    data = r.get(f"user:{username}")
    if data:
        return json.loads(data)
    return None


def set_cached_user(username: str, user_data: dict, expire_seconds: int = 300):
    """缓存用户信息，默认5分钟过期"""
    r.setex(f"user:{username}", expire_seconds, json.dumps(user_data))


def delete_cached_user(username: str):
    """删除用户缓存（用户信息变更时调用）"""
    r.delete(f"user:{username}")


# ============ Token 黑名单 ============

def add_token_to_blacklist(token: str, expire_seconds: int):
    """将 token 加入黑名单，过期时间与 token 剩余有效期一致"""
    r.setex(f"blacklist:{token}", expire_seconds, "1")


def is_token_blacklisted(token: str) -> bool:
    """检查 token 是否在黑名单中"""
    return r.exists(f"blacklist:{token}") > 0


# ============ 登录频率限制 ============

def check_login_rate_limit(key: str, max_attempts: int = 5, window_seconds: int = 300) -> dict:
    """
    检查登录频率
    key: 限流的维度（如 IP 或用户名）
    max_attempts: 窗口期内最大尝试次数
    window_seconds: 时间窗口（默认5分钟）
    返回: {"allowed": bool, "remaining": int, "retry_after": int}
    """
    redis_key = f"login_limit:{key}"
    current = r.get(redis_key)

    if current is None:
        # 第一次尝试，设置计数器
        r.setex(redis_key, window_seconds, 1)
        return {"allowed": True, "remaining": max_attempts - 1, "retry_after": 0}

    current = int(current)
    if current >= max_attempts:
        # 超过限制
        ttl = r.ttl(redis_key)
        return {"allowed": False, "remaining": 0, "retry_after": ttl}

    # 未超限，计数+1
    r.incr(redis_key)
    return {"allowed": True, "remaining": max_attempts - current - 1, "retry_after": 0}


def reset_login_rate_limit(key: str):
    """登录成功后清除计数器"""
    r.delete(f"login_limit:{key}")
