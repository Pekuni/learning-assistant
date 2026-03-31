"""
Concurrent stress test for the learning assistant web app.

Simulates N students sending messages simultaneously to verify:
1. Concurrency control (semaphore queuing, no crashes)
2. Session isolation (no cross-talk between students)
3. Rate limiting (429 when exceeded)
4. Timeout handling (504 on slow responses)

Usage:
    python scripts/test_concurrent.py --base-url http://127.0.0.1:8765 --students 10 --messages 3
"""

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass, field

try:
    import httpx
except ImportError:
    print("需要安装 httpx: pip install httpx")
    sys.exit(1)


@dataclass
class StudentResult:
    student_id: str
    success: int = 0
    errors: int = 0
    rate_limited: int = 0
    timeouts: int = 0
    latencies: list = field(default_factory=list)
    responses: list = field(default_factory=list)


QUESTIONS = [
    "什么是贝尔曼方程？",
    "TD(0)和蒙特卡洛方法有什么区别？",
    "请解释策略梯度定理",
    "Q-learning的更新公式是什么？",
    "什么是探索与利用的权衡？",
    "DQN中经验回放的作用是什么？",
    "Actor-Critic方法的优势是什么？",
    "什么是马尔可夫性质？",
    "价值函数和动作价值函数有什么关系？",
    "PPO算法的核心思想是什么？",
]


async def login(client: httpx.AsyncClient, student_id: str, password: str) -> bool:
    """Login and get session cookie."""
    try:
        resp = await client.post(
            "/login",
            data={"student_id": student_id, "password": password},
            follow_redirects=False,
        )
        if resp.status_code not in (303, 302):
            print(f"  [{student_id}] 登录失败: HTTP {resp.status_code}")
            return False
        location = resp.headers.get("location", "")
        if "error" in location:
            print(f"  [{student_id}] 登录失败: 认证错误 (redirect={location})")
            return False
        return True
    except Exception as e:
        print(f"  [{student_id}] 登录失败: {e}")
        return False


async def send_message(client: httpx.AsyncClient, message: str) -> tuple[int, str, float]:
    """Send a chat message and return (status_code, response_text, latency_seconds)."""
    t0 = time.perf_counter()
    try:
        resp = await client.post(
            "/api/chat",
            json={"message": message},
            timeout=180.0,
        )
        latency = time.perf_counter() - t0
        if resp.status_code == 200:
            data = resp.json()
            return 200, data.get("response", "")[:100], latency
        return resp.status_code, resp.text[:100], latency
    except httpx.TimeoutException:
        return 504, "timeout", time.perf_counter() - t0
    except Exception as e:
        return 500, str(e)[:100], time.perf_counter() - t0


async def simulate_student(
    base_url: str,
    student_id: str,
    password: str,
    num_messages: int,
) -> StudentResult:
    """Simulate one student: login + send N messages sequentially."""
    result = StudentResult(student_id=student_id)

    async with httpx.AsyncClient(base_url=base_url, follow_redirects=True) as client:
        if not await login(client, student_id, password):
            result.errors = num_messages
            return result

        for i in range(num_messages):
            question = QUESTIONS[i % len(QUESTIONS)]
            status, text, latency = await send_message(client, question)

            result.latencies.append(latency)
            if status == 200:
                result.success += 1
                result.responses.append(text)
            elif status == 429:
                result.rate_limited += 1
            elif status == 504:
                result.timeouts += 1
            else:
                result.errors += 1

            # Small delay to simulate natural typing
            await asyncio.sleep(0.5)

    return result


async def check_session_isolation(base_url: str, students: list[dict]) -> bool:
    """Verify that student A's history doesn't contain student B's messages."""
    if len(students) < 2:
        return True

    print("\n--- Session 隔离测试 ---")
    passed = True
    for s in students[:3]:
        try:
            async with httpx.AsyncClient(base_url=base_url, follow_redirects=True) as client:
                if not await login(client, s["id"], s["password"]):
                    print(f"  [{s['id']}] 登录失败，跳过")
                    continue
                resp = await client.get("/api/history")
                if resp.status_code == 200:
                    data = resp.json()
                    messages = data.get("messages", [])
                    other_ids = [o["id"] for o in students if o["id"] != s["id"]]
                    for msg in messages:
                        content = msg.get("content", "")
                        for oid in other_ids:
                            if f"web_user:{oid}" in content:
                                print(f"  [FAIL] 学生 {s['id']} 的历史中包含 {oid} 的信息!")
                                passed = False
                    print(f"  [{s['id']}] 历史消息 {len(messages)} 条 - {'OK' if passed else 'FAIL'}")
        except httpx.ConnectError:
            print(f"  [{s['id']}] 无法连接服务器，跳过")
    return passed


async def test_rate_limit(base_url: str, student: dict, limit: int = 15) -> int:
    """Send many messages quickly to trigger rate limiting. Returns count of 429s."""
    print("\n--- 频率限制测试 ---")
    count_429 = 0

    async with httpx.AsyncClient(base_url=base_url, follow_redirects=True) as client:
        await login(client, student["id"], student["password"])
        for i in range(limit):
            status, _, _ = await send_message(client, f"频率测试 {i}")
            if status == 429:
                count_429 += 1

    print(f"  发送 {limit} 条, 收到 {count_429} 个 429 (频率限制)")
    return count_429


async def main():
    parser = argparse.ArgumentParser(description="Web 并发压测")
    parser.add_argument("--base-url", default="http://127.0.0.1:8765", help="Web 应用地址")
    parser.add_argument("--students", type=int, default=3, help="模拟学生数量")
    parser.add_argument("--messages", type=int, default=2, help="每人发送消息数")
    parser.add_argument("--password", default="rl2026", help="学生登录密码")
    parser.add_argument("--skip-rate-test", action="store_true", help="跳过频率限制测试")
    args = parser.parse_args()

    # Build student list
    students = [
        {"id": f"test_{i:04d}", "password": args.password}
        for i in range(1, args.students + 1)
    ]
    # Also try real students from users.jsonl
    try:
        from pathlib import Path
        users_file = Path.cwd() / ".nanobot" / "students" / "users.jsonl"
        if users_file.exists():
            real_students = []
            for line in users_file.read_text(encoding="utf-8").splitlines():
                rec = json.loads(line.strip())
                if rec.get("role", "student") == "student":
                    real_students.append({"id": str(rec["id"]), "password": args.password})
            if real_students:
                students = real_students[:args.students]
                print(f"使用 users.jsonl 中的 {len(students)} 个真实学生账号")
    except Exception:
        pass

    print(f"=== 并发压测: {len(students)} 学生, 每人 {args.messages} 条消息 ===")
    print(f"目标: {args.base_url}\n")

    # Phase 1: Concurrent messages
    print("--- 并发消息测试 ---")
    t0 = time.perf_counter()
    tasks = [
        simulate_student(args.base_url, s["id"], s["password"], args.messages)
        for s in students
    ]
    results = await asyncio.gather(*tasks)
    total_time = time.perf_counter() - t0

    # Report
    total_success = sum(r.success for r in results)
    total_errors = sum(r.errors for r in results)
    total_rate = sum(r.rate_limited for r in results)
    total_timeout = sum(r.timeouts for r in results)
    all_latencies = [l for r in results for l in r.latencies]

    print(f"\n{'='*50}")
    print(f"总耗时:     {total_time:.1f}s")
    print(f"成功:       {total_success}")
    print(f"错误:       {total_errors}")
    print(f"频率限制:   {total_rate}")
    print(f"超时:       {total_timeout}")
    if all_latencies:
        all_latencies.sort()
        print(f"延迟 P50:   {all_latencies[len(all_latencies)//2]:.1f}s")
        print(f"延迟 P95:   {all_latencies[int(len(all_latencies)*0.95)]:.1f}s")
        print(f"延迟 Max:   {all_latencies[-1]:.1f}s")
    print(f"{'='*50}")

    for r in results:
        avg_lat = sum(r.latencies) / len(r.latencies) if r.latencies else 0
        print(f"  [{r.student_id}] 成功={r.success} 错误={r.errors} 限流={r.rate_limited} 超时={r.timeouts} 平均延迟={avg_lat:.1f}s")

    # Phase 2: Session isolation
    await check_session_isolation(args.base_url, students)

    # Phase 3: Rate limiting
    if not args.skip_rate_test and students:
        await test_rate_limit(args.base_url, students[0])

    print("\n压测完成。")


if __name__ == "__main__":
    asyncio.run(main())
