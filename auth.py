from datetime import datetime, timedelta
from fastapi.security import OAuth2PasswordBearer
from fastapi import Depends, HTTPException
from jose import jwt, JWTError

from models import User
from cache import get_cached_user, set_cached_user, is_token_blacklisted

SECRET_KEY = 'my-secret-key'
ALGORITHM = 'HS256'
ACCESS_TOKEN_EXPIRE_MINUTES = 30


def create_access_token(data: dict, expires_delta: timedelta = None):
  to_encode = data.copy()
  if expires_delta:
    expire = datetime.utcnow() + expires_delta
  else:
    expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
  to_encode.update({"exp": expire})
  encoded_jwt = jwt.encode(to_encode, SECRET_KEY, ALGORITHM)
  return encoded_jwt

# FastAPI 中用于处理 OAuth2 身份验证流程的一种依赖项配置。
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")

async def get_current_user(token: str = Depends(oauth2_scheme)):
  credentials_exception = HTTPException(
    status_code=401,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
  )

  # 1. 检查 token 是否在黑名单中（已登出）
  if is_token_blacklisted(token):
    raise HTTPException(
      status_code=401,
      detail="Token has been revoked",
      headers={"WWW-Authenticate": "Bearer"},
    )

  try:
    # 2. 解码 JWT
    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])

    exp = payload.get("exp")
    if exp is None or datetime.utcnow().timestamp() > exp:
      raise HTTPException(
        status_code=401,
        detail="Token has expired",
        headers={"WWW-Authenticate": "Bearer"},
      )

    username: str = payload.get("user")
    if username is None:
      raise credentials_exception

    # 3. 先查缓存，缓存没有再查数据库
    cached = get_cached_user(username)
    if cached:
      # 缓存命中，用缓存数据重建 User 对象（不触发数据库）
      user = User(**cached)
    else:
      # 缓存未命中，查数据库
      user = await User.get_or_none(username=username)
      if user is None:
        raise credentials_exception
      # 写入缓存，过期时间与 token 剩余有效期对齐
      remaining = int(exp - datetime.utcnow().timestamp())
      set_cached_user(username, {
        "id": user.id,
        "username": user.username,
        "hashed_password": user.hashed_password,
      }, expire_seconds=max(remaining, 60))

  except JWTError:
    raise credentials_exception
  return user
