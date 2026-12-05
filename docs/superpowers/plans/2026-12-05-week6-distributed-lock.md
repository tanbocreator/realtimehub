# W6 Day 1：分布式锁（误删复现 + 两版演进）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 复现"锁误删"经典问题；实现 `core/lock.py` 两版释放（naive DEL vs Lua 比较删除）；把 W3 缓存互斥锁升级为安全释放。

**Architecture:** `app/core/lock.py` 提供 `acquire_lock`（SET NX EX + uuid token）、`release_lock_naive`（错误示范）、`release_lock`（Lua `if get==token then del`）；`app/social/service/cache.py` 的 `shop:lock` 改用这套工具。

**Tech Stack:** redis.asyncio、Lua、pytest。

**Spec:** `docs/superpowers/specs/2026-12-04-realtimehub-architecture-design.md`（§4.2 `shop:lock`、§6 W6）

## Global Constraints

- 环境同前：VM 仓库、`.venv/bin/python`、代理、`sync`、中文注释、每 Task commit+文档、推送重试、既有 77 测试全绿
- 锁参数：默认 TTL 10s；token=uuid4 hex；释放脚本严格 `GET==token 才 DEL`
- 不改缓存三兄弟的行为语义（命中/穿透/击穿/雪崩测试必须保持绿）

## Review Focus

- 误删场景必须被两个测试分别证明：naive 版会删掉别人的锁；Lua 版不会 → Task 1 测试
- 释放他人锁必须返回 False 且不动 key → Task 1 测试
- 缓存互斥锁升级后行为不变（25 抢 1 仍单飞）→ Task 2 跑既有 cache 测试
- Lua 释放脚本不能用字符串拼 key（防注入）→ 使用 KEYS/ARGV
- token 丢失/None 的释放应安全失败 → Task 1 测试

---

### Task 1: `app/core/lock.py` + 误删复现（Day1）

**Files:**
- Create: `app/core/lock.py`
- Create: `scripts/lock_misdelete_demo.py`
- Test: `tests/test_lock.py`
- Create: `docs/Week6-Day1-学习笔记.md`

**Interfaces:**
- Produces:
  - `async def acquire_lock(redis, key: str, ttl_seconds: int = 10) -> str | None`（成功返回 token；已被占用返回 None）
  - `async def release_lock_naive(redis, key: str, token: str | None) -> None`（错误示范：直接 DEL）
  - `async def release_lock(redis, key: str, token: str | None) -> bool`（Lua 比较 token 再删；非本人/None 返回 False）

- [ ] **Step 1: 写失败测试 `tests/test_lock.py`**

```python
# W6 Day1：分布式锁 acquire/release 语义 + 误删复现
import asyncio
import uuid

from redis import asyncio as aioredis

from app.core.lock import acquire_lock, release_lock, release_lock_naive


def _redis():
    return aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)


def _key():
    return f"test:lock:{uuid.uuid4().hex[:8]}"


def test_acquire_and_second_acquire_fails():
    async def go():
        redis = _redis()
        key = _key()
        try:
            token = await acquire_lock(redis, key, ttl_seconds=10)
            assert token is not None
            assert await acquire_lock(redis, key, ttl_seconds=10) is None
            assert await release_lock(redis, key, token) is True
            assert await redis.get(key) is None
        finally:
            await redis.delete(key)
            await redis.aclose()
    asyncio.run(go())


def test_release_only_own_lock():
    async def go():
        redis = _redis()
        key = _key()
        try:
            token_a = await acquire_lock(redis, key, ttl_seconds=10)
            assert await release_lock(redis, key, "someone-else") is False
            assert await redis.get(key) == token_a       # 别人的锁未被删
            assert await release_lock(redis, key, token_a) is True
        finally:
            await redis.delete(key)
            await redis.aclose()
    asyncio.run(go())


def test_naive_release_deletes_others_lock():
    """误删复现：A 的锁过期 → B 拿锁 → A 用 naive 释放 → 把 B 的锁删了。"""
    async def go():
        redis = _redis()
        key = _key()
        try:
            token_a = await acquire_lock(redis, key, ttl_seconds=10)
            await redis.pexpire(key, 30)                 # 模拟 A 的锁即将过期
            await asyncio.sleep(0.05)
            token_b = await acquire_lock(redis, key, ttl_seconds=10)
            assert token_b is not None and token_b != token_a
            await release_lock_naive(redis, key, token_a) # A 迟到的释放
            assert await redis.get(key) is None           # ← B 的锁被误删（错误行为被复现）
        finally:
            await redis.delete(key)
            await redis.aclose()
    asyncio.run(go())


def test_lua_release_preserves_others_lock_after_expiry():
    """正确版：同样的时序，A 迟到的 release_lock 不应删掉 B 的锁。"""
    async def go():
        redis = _redis()
        key = _key()
        try:
            token_a = await acquire_lock(redis, key, ttl_seconds=10)
            await redis.pexpire(key, 30)
            await asyncio.sleep(0.05)
            token_b = await acquire_lock(redis, key, ttl_seconds=10)
            assert await release_lock(redis, key, token_a) is False
            assert await redis.get(key) == token_b
        finally:
            await redis.delete(key)
            await redis.aclose()
    asyncio.run(go())
```

- [ ] **Step 2: 红灯**：`pytest tests/test_lock.py -q` → ImportError
- [ ] **Step 3: 实现 `app/core/lock.py`**

```python
"""分布式锁（W6 Day1）：SET NX EX 加锁；Lua 比较 token 后安全释放。"""
import uuid

# 释放锁的原子脚本：只有值等于自己的 token 才删除（GET+DEL 两步的非原子版本会误删）
RELEASE_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""


async def acquire_lock(redis, key: str, ttl_seconds: int = 10) -> str | None:
    token = uuid.uuid4().hex
    ok = await redis.set(key, token, nx=True, ex=ttl_seconds)
    return token if ok else None


async def release_lock_naive(redis, key: str, token: str | None) -> None:
    """错误示范：直接 DEL——锁过期被别人拿到后，会误删别人的锁。"""
    await redis.delete(key)


async def release_lock(redis, key: str, token: str | None) -> bool:
    """正确版：Lua 原子比较 token 再删除。"""
    if not token:
        return False
    return bool(await redis.eval(RELEASE_LUA, 1, key, token))
```

- [ ] **Step 4: 绿灯 + 误删演示脚本**

`scripts/lock_misdelete_demo.py`：按测试同款时序打印时间线（A 加锁→过期→B 加锁→A naive 释放→key 没了→重演正确版）；运行输出记录进 Day1 文档。

- [ ] **Step 5: 全量 + 提交 + Day1 文档**

```bash
.venv/bin/python -m pytest tests/ -q                 # 77 + 4 = 81
git add app/core/lock.py tests/test_lock.py scripts/lock_misdelete_demo.py docs/Week6-Day1-学习笔记.md
git commit -m "feat: distributed lock with safe lua release and misdelete demo

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 2: 缓存互斥锁升级（复用安全释放）

**Files:**
- Modify: `app/social/service/cache.py`
- Test: 既有 `tests/test_cache.py`（必须保持全绿）

**Interfaces:**
- Consumes: `app.core.lock.acquire_lock / release_lock`
- Produces: `shop:lock` 的加锁/释放改走 core.lock；对外行为不变（击穿单飞测试仍通过）

- [ ] **Step 1: 重构 cache.py**

把 `token = uuid4; set(nx, ex=LOCK_TTL)` 改为 `token = await acquire_lock(redis, lock_key, LOCK_TTL)`（None → 未抢到）；
释放块 `GET 对比 + DELETE` 改为 `await release_lock(redis, lock_key, token)`；删除不再使用的 uuid import。

- [ ] **Step 2: 全量测试（缓存行为不变）**

```bash
.venv/bin/python -m pytest tests/test_cache.py -v    # 5 passed（含并发单飞）
.venv/bin/python -m pytest tests/ -q
git add app/social/service/cache.py
git commit -m "refactor: use safe distributed lock for shop cache rebuild

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```
