"""
转账服务 - 演示并发控制与死锁规避

核心知识点：
1. 悲观锁（SELECT ... FOR UPDATE）：锁住行，其他事务必须等待
2. 乐观锁（version 字段）：不加锁，提交时检查版本号是否变化
3. 死锁规避：固定加锁顺序（按 user_id 排序）
4. 事务隔离：确保转账的原子性
"""
from decimal import Decimal
from tortoise.transactions import in_transaction
from tortoise.exceptions import OperationalError
from models import Wallet, TransferLog


class InsufficientBalanceError(Exception):
    """余额不足"""
    pass


class OptimisticLockError(Exception):
    """乐观锁冲突（版本号不匹配）"""
    pass


# ============================================================
# 方案一：悲观锁 + 固定加锁顺序（推荐用于转账场景）
# ============================================================

async def transfer_pessimistic(from_user_id: int, to_user_id: int, amount: Decimal) -> TransferLog:
    """
    悲观锁转账

    关键点：
    - SELECT ... FOR UPDATE 会锁住这一行，其他事务读同一行会阻塞
    - 固定按 user_id 从小到大加锁，避免死锁
    - 整个操作在一个事务内，要么全成功要么全回滚

    死锁场景（如果不固定顺序）：
      事务A: 锁住用户1 → 等待锁用户2
      事务B: 锁住用户2 → 等待锁用户1
      → 互相等待 → 死锁！

    解决方案：所有事务统一按 user_id 从小到大加锁
      事务A: 锁住用户1 → 锁住用户2 → 执行
      事务B: 等待锁用户1（因为A持有）→ A完成后获得锁 → 执行
      → 不会死锁
    """
    if from_user_id == to_user_id:
        raise ValueError("不能给自己转账")
    if amount <= 0:
        raise ValueError("转账金额必须大于0")

    # 固定加锁顺序：按 user_id 从小到大
    first_id, second_id = sorted([from_user_id, to_user_id])

    async with in_transaction() as conn:
        # 按固定顺序加锁（FOR UPDATE）
        first_wallet = await Wallet.filter(user_id=first_id).using_db(conn).select_for_update().first()
        second_wallet = await Wallet.filter(user_id=second_id).using_db(conn).select_for_update().first()

        # 确定谁是转出方、谁是转入方
        if from_user_id == first_id:
            from_wallet, to_wallet = first_wallet, second_wallet
        else:
            from_wallet, to_wallet = second_wallet, first_wallet

        if from_wallet is None or to_wallet is None:
            raise ValueError("钱包不存在")

        # 检查余额
        if from_wallet.balance < amount:
            log = TransferLog(
                from_user_id=from_user_id,
                to_user_id=to_user_id,
                amount=amount,
                status="failed",
                remark="余额不足",
            )
            await log.save(using_db=conn)
            raise InsufficientBalanceError(f"余额不足，当前余额: {from_wallet.balance}")

        # 执行转账
        from_wallet.balance -= amount
        to_wallet.balance += amount

        await from_wallet.save(using_db=conn, update_fields=["balance", "updated_at"])
        await to_wallet.save(using_db=conn, update_fields=["balance", "updated_at"])

        # 记录转账日志
        log = TransferLog(
            from_user_id=from_user_id,
            to_user_id=to_user_id,
            amount=amount,
            status="success",
            remark="悲观锁转账",
        )
        await log.save(using_db=conn)

    return log


# ============================================================
# 方案二：乐观锁（适合冲突较少的场景）
# ============================================================

async def transfer_optimistic(from_user_id: int, to_user_id: int, amount: Decimal, max_retries: int = 3) -> TransferLog:
    """
    乐观锁转账

    关键点：
    - 不加锁，读取时记录 version
    - 更新时带上 WHERE version = old_version 条件
    - 如果 version 已被其他事务改了，affected_rows = 0，说明有冲突
    - 冲突后重试（有限次数）

    优点：不阻塞其他事务，并发性能好
    缺点：高冲突场景下重试多，反而更慢
    适用：冲突概率低的场景（如大部分用户不会同时被转账）
    """
    if from_user_id == to_user_id:
        raise ValueError("不能给自己转账")
    if amount <= 0:
        raise ValueError("转账金额必须大于0")

    for attempt in range(max_retries):
        # 读取当前状态（不加锁）
        from_wallet = await Wallet.get_or_none(user_id=from_user_id)
        to_wallet = await Wallet.get_or_none(user_id=to_user_id)

        if from_wallet is None or to_wallet is None:
            raise ValueError("钱包不存在")

        if from_wallet.balance < amount:
            raise InsufficientBalanceError(f"余额不足，当前余额: {from_wallet.balance}")

        # 记住当前版本号
        from_version = from_wallet.version
        to_version = to_wallet.version

        async with in_transaction() as conn:
            # 用 version 条件更新转出方
            from_updated = await Wallet.filter(
                user_id=from_user_id,
                version=from_version
            ).using_db(conn).update(
                balance=from_wallet.balance - amount,
                version=from_version + 1
            )

            if from_updated == 0:
                # 版本号不匹配，说明被其他事务修改了，重试
                continue

            # 更新转入方
            to_updated = await Wallet.filter(
                user_id=to_user_id,
                version=to_version
            ).using_db(conn).update(
                balance=to_wallet.balance + amount,
                version=to_version + 1
            )

            if to_updated == 0:
                # 转入方被修改了，事务内抛异常触发回滚
                raise OptimisticLockError("转入方版本冲突")

            # 两边都更新成功，记录日志
            log = TransferLog(
                from_user_id=from_user_id,
                to_user_id=to_user_id,
                amount=amount,
                status="success",
                remark=f"乐观锁转账(第{attempt + 1}次尝试)",
            )
            await log.save(using_db=conn)
            return log

    # 重试耗尽
    log = TransferLog(
        from_user_id=from_user_id,
        to_user_id=to_user_id,
        amount=amount,
        status="failed",
        remark=f"乐观锁冲突，重试{max_retries}次后失败",
    )
    await log.save()
    raise OptimisticLockError(f"转账失败：并发冲突过多，请稍后重试")
