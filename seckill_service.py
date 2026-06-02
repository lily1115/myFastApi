"""
秒杀服务 - 演示分布式锁与超卖防护

核心知识点：
1. Redis 分布式锁：多个进程/实例之间互斥，同一时刻只有一个请求能操作库存
2. 乐观锁扣库存：高并发下用 version 字段 CAS 操作
3. 库存预扣（Redis 预减）：先在 Redis 中扣减，减少数据库压力

超卖问题：
  100个人同时抢最后1件商品
  -> 都读到 stock=1 -> 都认为有库存 -> 都执行 stock-1 -> 库存变成 -99
  -> 超卖了99件！
"""
import asyncio
import uuid
from decimal import Decimal
from tortoise.transactions import in_transaction
from models import Product, OrderLog, Wallet
from cache import r


class SeckillError(Exception):
    """秒杀失败"""
    pass


class StockNotEnoughError(SeckillError):
    """库存不足"""
    pass


class RedisLock:
    """
    Redis 分布式锁（异步版本，适配 asyncio）

    关键：用 asyncio.sleep() 替代 time.sleep()
    原因：FastAPI 运行在 asyncio 事件循环上，time.sleep() 会阻塞整个事件循环，
         导致所有协程都无法执行，包括持有锁的那个请求的数据库操作。
    """

    def __init__(self, key: str, timeout: int = 10):
        self.key = f"lock:{key}"
        self.timeout = timeout
        self.identifier = str(uuid.uuid4())
        self.acquired = False

    async def acquire(self, retry_times: int = 10, retry_delay: float = 0.05) -> bool:
        """尝试获取锁（异步，不阻塞事件循环）"""
        for i in range(retry_times):
            result = r.set(self.key, self.identifier, nx=True, ex=self.timeout)
            if result:
                self.acquired = True
                return True
            await asyncio.sleep(retry_delay)
        return False

    def release(self) -> bool:
        """释放锁，用 Lua 脚本保证检查+删除的原子性"""
        if not self.acquired:
            return False

        lua_script = """
        if redis.call("get", KEYS[1]) == ARGV[1] then
            return redis.call("del", KEYS[1])
        else
            return 0
        end
        """
        result = r.eval(lua_script, 1, self.key, self.identifier)
        self.acquired = False
        return result == 1

    async def __aenter__(self):
        if not await self.acquire():
            raise SeckillError("系统繁忙，请稍后重试")
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self.release()
        return False


async def seckill_with_lock(user_id: int, product_id: int, quantity: int = 1) -> OrderLog:
    """
    方案一：分布式锁秒杀

    优点：逻辑简单，不会超卖
    缺点：锁粒度大，同一商品的所有请求串行化，吞吐量低
    """
    lock_key = f"seckill:product:{product_id}"

    async with RedisLock(lock_key, timeout=5):
        async with in_transaction() as conn:
            product = await Product.filter(id=product_id).using_db(conn).first()
            if product is None:
                raise SeckillError("商品不存在")

            if product.stock < quantity:
                raise StockNotEnoughError(f"库存不足，剩余: {product.stock}")

            product.stock -= quantity
            await product.save(using_db=conn, update_fields=["stock"])

            order = OrderLog(
                user_id=user_id,
                product_id=product_id,
                quantity=quantity,
                total_price=product.price * quantity,
                status="success",
            )
            await order.save(using_db=conn)

    return order


async def init_product_stock(product_id: int, stock: int):
    """初始化商品库存到 Redis"""
    r.set(f"product:stock:{product_id}", stock)


async def seckill_with_redis_prededuct(user_id: int, product_id: int, quantity: int = 1) -> OrderLog:
    """
    方案二：Redis 预减库存秒杀

    流程：
    1. Redis DECRBY 预减库存（原子操作，极快）
    2. 预减后 < 0 说明库存不够，回滚并拒绝
    3. 预减成功后，数据库乐观锁扣减（兜底防超卖）
    4. 数据库失败则重试，重试耗尽则回滚 Redis
    """
    stock_key = f"product:stock:{product_id}"

    remaining = r.decrby(stock_key, quantity)

    if remaining < 0:
        r.incrby(stock_key, quantity)
        raise StockNotEnoughError("商品已售罄")

    max_retries = 3
    for attempt in range(max_retries):
        try:
            async with in_transaction() as conn:
                product = await Product.filter(id=product_id).using_db(conn).first()
                if product is None:
                    raise SeckillError("商品不存在")

                old_version = product.version

                updated = await Product.filter(
                    id=product_id,
                    version=old_version,
                    stock__gte=quantity
                ).using_db(conn).update(
                    stock=product.stock - quantity,
                    version=old_version + 1
                )

                if updated == 0:
                    if attempt < max_retries - 1:
                        await asyncio.sleep(0.01)
                        continue
                    else:
                        r.incrby(stock_key, quantity)
                        raise SeckillError("库存扣减失败，请重试")

                order = OrderLog(
                    user_id=user_id,
                    product_id=product_id,
                    quantity=quantity,
                    total_price=product.price * quantity,
                    status="success",
                )
                await order.save(using_db=conn)

            return order

        except SeckillError:
            raise
        except Exception as e:
            r.incrby(stock_key, quantity)
            raise SeckillError(f"秒杀异常: {e}")

    r.incrby(stock_key, quantity)
    raise SeckillError("秒杀失败")
