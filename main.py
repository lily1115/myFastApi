import uvicorn
import traceback
from fastapi import FastAPI, HTTPException, Request, Form, Depends
from fastapi.responses import JSONResponse
from tortoise.contrib.fastapi import register_tortoise
from models import User, UserOut, UserCreate, Wallet, Product, TransferRequest, SeckillRequest
from password_hash import get_password_hash
from auth import create_access_token, get_current_user, oauth2_scheme, SECRET_KEY, ALGORITHM
from password_hash import verify_password
from cache import (
    add_token_to_blacklist,
    check_login_rate_limit,
    reset_login_rate_limit,
    delete_cached_user
)
from transfer_service import (
    transfer_pessimistic,
    transfer_optimistic,
    InsufficientBalanceError,
    OptimisticLockError,
)
from seckill_service import (
    seckill_with_lock,
    seckill_with_redis_prededuct,
    init_product_stock,
    SeckillError,
    StockNotEnoughError,
)
from typing import Annotated
from datetime import datetime
from decimal import Decimal
from jose import jwt

app = FastAPI()


# 全局异常处理器 - 捕获所有未处理的异常，打印到控制台
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
  print(f"\n{'='*50}")
  print(f"未处理的异常: {type(exc).__name__}: {exc}")
  traceback.print_exc()
  print(f"{'='*50}\n")
  return JSONResponse(status_code=500, content={"detail": f"Internal Server Error: {exc}"})


# 注册Tortoise ORM
register_tortoise(
  app,
  db_url="mysql://root:admin@localhost:3306/mytestdb",
  modules={"models": ['models']},
  generate_schemas=False,
  add_exception_handlers=True,
)


# ============ 用户认证相关 ============

@app.get('/user/me', response_model=UserOut)
async def read_users_me(current_user: User = Depends(get_current_user)):
  return current_user


@app.post("/login")
async def login(request: Request, username: Annotated[str, Form()], password: Annotated[str, Form()]):
  client_ip = request.client.host
  limit_key = f"{client_ip}:{username}"

  rate_check = check_login_rate_limit(limit_key, max_attempts=5, window_seconds=300)
  if not rate_check["allowed"]:
    raise HTTPException(
      status_code=429,
      detail=f"登录尝试过于频繁，请在 {rate_check['retry_after']} 秒后重试"
    )

  user = await User.get_or_none(username=username)
  if not user or not verify_password(password, user.hashed_password):
    raise HTTPException(status_code=400, detail="Incorrect username or password")

  reset_login_rate_limit(limit_key)
  access_token = create_access_token(data={"user": username})
  return {"access_token": access_token, "token_type": "bearer"}


@app.post("/logout")
async def logout(token: str = Depends(oauth2_scheme)):
  """登出：将当前 token 加入黑名单"""
  try:
    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    username = payload.get("user")
    exp = payload.get("exp")

    if username:
      delete_cached_user(username)

    if exp:
      remaining = int(exp - datetime.utcnow().timestamp())
      if remaining > 0:
        add_token_to_blacklist(token, expire_seconds=remaining)
    else:
      add_token_to_blacklist(token, expire_seconds=1800)
  except Exception:
    add_token_to_blacklist(token, expire_seconds=1800)

  return {"message": "Successfully logged out"}


@app.post('/register', response_model=UserOut)
async def register_user(user_in: UserCreate):
  try:
    hashed_password = get_password_hash(user_in.password)
    user_obj = User(username=user_in.username, hashed_password=hashed_password)
    await user_obj.save()
    # 注册时自动创建钱包，初始余额 1000（方便测试）
    await Wallet.create(user_id=user_obj.id, balance=Decimal("1000.00"))
    return user_obj
  except Exception as e:
    print(f"注册异常: {type(e).__name__}: {e}")
    traceback.print_exc()
    raise HTTPException(status_code=400, detail=str(e))


# ============ 钱包 & 转账相关 ============

@app.get("/wallet/balance")
async def get_balance(current_user: User = Depends(get_current_user)):
  """查询当前用户余额"""
  wallet = await Wallet.get_or_none(user_id=current_user.id)
  if wallet is None:
    raise HTTPException(status_code=404, detail="钱包不存在")
  return {"user_id": current_user.id, "username": current_user.username, "balance": float(wallet.balance)}


@app.post("/wallet/transfer/pessimistic")
async def api_transfer_pessimistic(req: TransferRequest, current_user: User = Depends(get_current_user)):
  """
  悲观锁转账（SELECT FOR UPDATE + 固定加锁顺序防死锁）
  适合：转账、扣款等对一致性要求高的场景
  """
  to_user = await User.get_or_none(username=req.to_username)
  if to_user is None:
    raise HTTPException(status_code=404, detail="目标用户不存在")
  if to_user.id == current_user.id:
    raise HTTPException(status_code=400, detail="不能给自己转账")

  try:
    log = await transfer_pessimistic(
      from_user_id=current_user.id,
      to_user_id=to_user.id,
      amount=Decimal(str(req.amount))
    )
    return {"message": "转账成功", "transfer_id": log.id, "amount": req.amount}
  except InsufficientBalanceError as e:
    raise HTTPException(status_code=400, detail=str(e))
  except ValueError as e:
    raise HTTPException(status_code=400, detail=str(e))


@app.post("/wallet/transfer/optimistic")
async def api_transfer_optimistic(req: TransferRequest, current_user: User = Depends(get_current_user)):
  """
  乐观锁转账（version 字段 CAS）
  适合：并发冲突较少的场景，性能更好但可能需要重试
  """
  to_user = await User.get_or_none(username=req.to_username)
  if to_user is None:
    raise HTTPException(status_code=404, detail="目标用户不存在")
  if to_user.id == current_user.id:
    raise HTTPException(status_code=400, detail="不能给自己转账")

  try:
    log = await transfer_optimistic(
      from_user_id=current_user.id,
      to_user_id=to_user.id,
      amount=Decimal(str(req.amount))
    )
    return {"message": "转账成功", "transfer_id": log.id, "amount": req.amount}
  except InsufficientBalanceError as e:
    raise HTTPException(status_code=400, detail=str(e))
  except OptimisticLockError as e:
    raise HTTPException(status_code=409, detail=str(e))
  except ValueError as e:
    raise HTTPException(status_code=400, detail=str(e))


# ============ 秒杀相关 ============

@app.post("/seckill/init/{product_id}")
async def api_init_stock(product_id: int, current_user: User = Depends(get_current_user)):
  """初始化商品库存到 Redis（管理员操作，秒杀开始前调用）"""
  product = await Product.get_or_none(id=product_id)
  if product is None:
    raise HTTPException(status_code=404, detail="商品不存在")
  await init_product_stock(product_id, product.stock)
  return {"message": f"库存已同步到 Redis", "product": product.name, "stock": product.stock}


@app.post("/seckill/lock")
async def api_seckill_lock(req: SeckillRequest, current_user: User = Depends(get_current_user)):
  """
  分布式锁秒杀
  同一商品同一时刻只有一个请求能执行，简单但吞吐量低
  """
  try:
    order = await seckill_with_lock(
      user_id=current_user.id,
      product_id=req.product_id,
      quantity=req.quantity
    )
    return {"message": "秒杀成功", "order_id": order.id, "total_price": float(order.total_price)}
  except StockNotEnoughError as e:
    raise HTTPException(status_code=400, detail=str(e))
  except SeckillError as e:
    raise HTTPException(status_code=503, detail=str(e))


@app.post("/seckill/redis")
async def api_seckill_redis(req: SeckillRequest, current_user: User = Depends(get_current_user)):
  """
  Redis 预减库存秒杀（高并发推荐）
  先在 Redis 原子扣减拦截大部分请求，再用数据库乐观锁兜底
  """
  try:
    order = await seckill_with_redis_prededuct(
      user_id=current_user.id,
      product_id=req.product_id,
      quantity=req.quantity
    )
    return {"message": "秒杀成功", "order_id": order.id, "total_price": float(order.total_price)}
  except StockNotEnoughError as e:
    raise HTTPException(status_code=400, detail=str(e))
  except SeckillError as e:
    raise HTTPException(status_code=503, detail=str(e))


if __name__ == '__main__':
  uvicorn.run(app, port=8888)
