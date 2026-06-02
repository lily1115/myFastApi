"""
简单诊断脚本 - 逐步测试每个接口，定位问题
运行: python test_simple.py
"""
import asyncio
import httpx

BASE_URL = "http://localhost:8888"


async def main():
    async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
        # 测试1: 注册
        print("1. 测试注册...")
        try:
            resp = await client.post(f"{BASE_URL}/register", json={"username": "debug_user", "password": "123456"})
            print(f"   状态码: {resp.status_code}")
            print(f"   响应: {resp.text}")
        except Exception as e:
            print(f"   异常: {type(e).__name__}: {e}")

        # 测试2: 登录
        print("\n2. 测试登录...")
        try:
            resp = await client.post(f"{BASE_URL}/login", data={"username": "debug_user", "password": "123456"})
            print(f"   状态码: {resp.status_code}")
            print(f"   响应: {resp.text}")
            if resp.status_code == 200:
                token = resp.json()["access_token"]
            else:
                print("   登录失败，后续测试跳过")
                return
        except Exception as e:
            print(f"   异常: {type(e).__name__}: {e}")
            return

        headers = {"Authorization": f"Bearer {token}"}

        # 测试3: 查询余额
        print("\n3. 测试查询余额...")
        try:
            resp = await client.get(f"{BASE_URL}/wallet/balance", headers=headers)
            print(f"   状态码: {resp.status_code}")
            print(f"   响应: {resp.text}")
        except Exception as e:
            print(f"   异常: {type(e).__name__}: {e}")

        # 测试4: 注册第二个用户
        print("\n4. 注册第二个用户...")
        try:
            resp = await client.post(f"{BASE_URL}/register", json={"username": "debug_user2", "password": "123456"})
            print(f"   状态码: {resp.status_code}")
            print(f"   响应: {resp.text}")
        except Exception as e:
            print(f"   异常: {type(e).__name__}: {e}")

        # 测试5: 单笔转账
        print("\n5. 测试单笔转账...")
        try:
            resp = await client.post(
                f"{BASE_URL}/wallet/transfer/pessimistic",
                json={"to_username": "debug_user2", "amount": 10},
                headers=headers
            )
            print(f"   状态码: {resp.status_code}")
            print(f"   响应: {resp.text}")
        except Exception as e:
            print(f"   异常: {type(e).__name__}: {e}")


if __name__ == "__main__":
    asyncio.run(main())
