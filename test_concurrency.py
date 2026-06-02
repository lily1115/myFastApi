"""
并发测试脚本 - 验证转账和秒杀的并发安全性

运行方式：
  pip install httpx
  先启动服务: python main.py
  再运行测试: python test_concurrency.py

测试内容：
1. 并发转账：多个协程同时互相转账，验证总余额不变（不会凭空多钱或少钱）
2. 死锁测试：A→B 和 B→A 同时发生，验证不会死锁
3. 秒杀超卖测试：100个请求抢10件商品，验证不会超卖
"""
import asyncio
import httpx
import time


BASE_URL = "http://localhost:8888"


async def register_and_login(client: httpx.AsyncClient, username: str, password: str) -> str:
    """注册并登录，返回 token"""
    # 注册（如果已存在会失败，忽略）
    await client.post(f"{BASE_URL}/register", json={"username": username, "password": password})
    # 登录
    resp = await client.post(f"{BASE_URL}/login", data={"username": username, "password": password})
    if resp.status_code != 200:
        raise Exception(f"登录失败: {resp.text}")
    return resp.json()["access_token"]


async def get_balance(client: httpx.AsyncClient, token: str) -> float:
    """查询余额"""
    resp = await client.get(f"{BASE_URL}/wallet/balance", headers={"Authorization": f"Bearer {token}"})
    return resp.json()["balance"]


# ============================================================
# 测试1：并发转账 - 验证余额一致性
# ============================================================

async def test_concurrent_transfer():
    """
    场景：用户A有1000元，同时发起10笔转账给B，每笔100元
    预期：只有前10笔成功（刚好花完），或者部分失败（余额不足）
    关键验证：A余额 + B余额 = 2000（总量守恒）
    """
    print("\n" + "=" * 60)
    print("测试1：并发转账 - 余额一致性验证")
    print("=" * 60)

    async with httpx.AsyncClient(trust_env=False) as client:
        # 准备两个用户
        token_a = await register_and_login(client, "test_user_a", "123456")
        token_b = await register_and_login(client, "test_user_b", "123456")

        # 查看初始余额
        balance_a = await get_balance(client, token_a)
        balance_b = await get_balance(client, token_b)
        total_before = balance_a + balance_b
        print(f"初始余额 - A: {balance_a}, B: {balance_b}, 总计: {total_before}")

        # 并发发起10笔转账，每笔50元
        async def do_transfer(i):
            resp = await client.post(
                f"{BASE_URL}/wallet/transfer/optimistic",
                json={"to_username": "test_user_b", "amount": 50},
                headers={"Authorization": f"Bearer {token_a}"}
            )
            status = "成功" if resp.status_code == 200 else f"失败({resp.json().get('detail', '')})"
            print(f"  转账 #{i}: {status}")
            return resp.status_code == 200

        # 同时发起
        start = time.time()
        results = await asyncio.gather(*[do_transfer(i) for i in range(10)])
        elapsed = time.time() - start

        success_count = sum(results)
        print(f"\n结果：{success_count}/10 笔成功，耗时 {elapsed:.2f}s")

        # 验证总余额守恒
        balance_a = await get_balance(client, token_a)
        balance_b = await get_balance(client, token_b)
        total_after = balance_a + balance_b
        print(f"最终余额 - A: {balance_a}, B: {balance_b}, 总计: {total_after}")

        if abs(total_before - total_after) < 0.01:
            print("✓ 通过：总余额守恒，没有凭空产生或丢失金额")
        else:
            print(f"✗ 失败：总余额不一致！差额: {total_after - total_before}")


# ============================================================
# 测试2：死锁测试 - A→B 和 B→A 同时转账
# ============================================================

async def test_deadlock_avoidance():
    """
    场景：A给B转账 和 B给A转账 同时发生
    如果没有固定加锁顺序，这里会死锁
    预期：两笔都能完成（不会卡住超时）
    """
    print("\n" + "=" * 60)
    print("测试2：死锁规避 - 双向同时转账")
    print("=" * 60)

    async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
        token_a = await register_and_login(client, "test_user_a", "123456")
        token_b = await register_and_login(client, "test_user_b", "123456")

        balance_a = await get_balance(client, token_a)
        balance_b = await get_balance(client, token_b)
        print(f"初始余额 - A: {balance_a}, B: {balance_b}")

        async def a_to_b():
            resp = await client.post(
                f"{BASE_URL}/wallet/transfer/optimistic",
                json={"to_username": "test_user_b", "amount": 10},
                headers={"Authorization": f"Bearer {token_a}"}
            )
            return "A→B", resp.status_code, resp.json()

        async def b_to_a():
            resp = await client.post(
                f"{BASE_URL}/wallet/transfer/optimistic",
                json={"to_username": "test_user_a", "amount": 10},
                headers={"Authorization": f"Bearer {token_b}"}
            )
            return "B→A", resp.status_code, resp.json()

        start = time.time()
        results = await asyncio.gather(a_to_b(), b_to_a(), return_exceptions=True)
        elapsed = time.time() - start

        for result in results:
            if isinstance(result, Exception):
                print(f"  异常: {result}")
            else:
                direction, code, body = result
                status = "成功" if code == 200 else f"失败({body.get('detail', '')})"
                print(f"  {direction}: {status}")

        if elapsed < 10:
            print(f"\n✓ 通过：双向转账在 {elapsed:.2f}s 内完成，没有死锁")
        else:
            print(f"\n✗ 失败：耗时 {elapsed:.2f}s，可能发生了死锁")


# ============================================================
# 测试3：秒杀超卖测试
# ============================================================

async def test_seckill_oversell():
    """
    场景：商品库存10件，50个用户同时抢购
    预期：最多卖出10件，不会超卖
    """
    print("\n" + "=" * 60)
    print("测试3：秒杀超卖测试 - 50人抢10件商品")
    print("=" * 60)

    async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
        # 用 test_user_a 初始化库存（需要先在数据库中创建商品）
        token_a = await register_and_login(client, "test_user_a", "123456")

        # 初始化库存到 Redis
        resp = await client.post(
            f"{BASE_URL}/seckill/init/1",
            headers={"Authorization": f"Bearer {token_a}"}
        )
        if resp.status_code != 200:
            print(f"  初始化库存失败: {resp.text}")
            print("  提示：请先在数据库中创建商品记录")
            print("  INSERT INTO product (name, price, stock) VALUES ('测试商品', 99.00, 10);")
            return

        print(f"  库存已初始化: {resp.json()}")

        # 50个并发请求抢购
        async def do_seckill(user_index):
            resp = await client.post(
                f"{BASE_URL}/seckill/lock",
                json={"product_id": 1, "quantity": 1},
                headers={"Authorization": f"Bearer {token_a}"}
            )
            return resp.status_code == 200

        start = time.time()
        results = await asyncio.gather(*[do_seckill(i) for i in range(50)])
        elapsed = time.time() - start

        success_count = sum(results)
        fail_count = len(results) - success_count

        print(f"\n结果：")
        print(f"  成功: {success_count} 笔")
        print(f"  失败: {fail_count} 笔")
        print(f"  耗时: {elapsed:.2f}s")

        if success_count <= 10:
            print(f"\n✓ 通过：卖出 {success_count} 件，没有超卖（库存10件）")
        else:
            print(f"\n✗ 失败：卖出 {success_count} 件，超卖了 {success_count - 10} 件！")


# ============================================================
# 主函数
# ============================================================

async def main():
    print("并发安全性测试")
    print("请确保服务已启动: python main.py")
    print("请确保 Redis 已启动: redis-cli ping")

    # try:
    #     await test_concurrent_transfer()
    # except Exception as e:
    #     print(f"测试1异常: {e}")
    #
    # try:
    #     await test_deadlock_avoidance()
    # except Exception as e:
    #     print(f"测试2异常: {e}")

    try:
        await test_seckill_oversell()
    except Exception as e:
        print(f"测试3异常: {e}")

    print("\n" + "=" * 60)
    print("全部测试完成")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
