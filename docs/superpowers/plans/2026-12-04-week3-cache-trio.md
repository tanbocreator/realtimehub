# W3 Day 2-5：缓存三兄弟 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 商铺详情接口按 Cache Aside 实现，并在 4 条演进提交里依次加入防穿透（空值缓存）、防击穿（互斥锁）、防雪崩（随机 TTL），每步都有测试证明。

**Architecture:** 新建 `app/social/` 域（models/router/service/cache.py）；`get_shop_detail(shop_id, db, redis)` 为唯一缓存入口；`GET /api/v1/shops/{id}` 组合 `get_db` 与 `get_redis_pool()`；测试用 FakeDb（计数）+ 真实 Redis 验证行为。

**Tech Stack:** FastAPI、SQLAlchemy async、redis.asyncio、Alembic、pytest（asyncio.run 风格，无 pytest-asyncio）。

**Spec:** `docs/superpowers/specs/2026-12-04-realtimehub-architecture-design.md`（§4 Redis Key、§5.3 缓存三兄弟、§6 W3 里程碑）

## Global Constraints

- 环境同主项目：VM `/home/tanbo/realtimehub`，`.venv/bin/python`；uv/pip/git 需代理（v2rayN 运行中）
- 精确参数（来自 spec/学习路线，不得改）：空值 TTL **60s**；锁 `SET shop:lock:{id} <uuid> NX EX 10`；重试间隔 **50ms**；正常 TTL **3600 + random(0,300)** 秒
- 既有 22 个测试（W3 Day1 后）必须保持全绿；中文注释；每 Task 独立 commit；推送失败重试
- 缓存测试连本机 Redis `127.0.0.1:6379`（容器已映射），每个测试用独立 shop id 并清理 key

## Review Focus

- 多实例/并发下锁失效：锁 key 必须带 NX+EX 10s，抢不到走重试而非直接查库 → Task 3 并发测试（20 并发仅 1 次 DB）
- 空值缓存必须是**空字符串**而非 JSON `null`，且 TTL 60s → Task 2 测试断言 `redis.get(key) == ""` 且后续请求不再查库
- 随机 TTL 要可观测：`TTL ∈ [3600, 3900]` → Task 4 测试断言范围
- 锁未释放（异常路径）会阻塞缓存重建 10s → Task 3 实现 `try/finally` 释放，测试覆盖成功路径后锁已删除
- 降级路径：抢不到锁且重试超时（1s）时直接查库但**不写缓存**，避免各请求重复重建 → Task 3 实现并注明

---

### Task 1: 商铺域脚手架 + Cache Aside 基础版（Day 2）

**Files:**
- Create: `app/social/__init__.py`
- Create: `app/social/models.py`（Shop）
- Create: `app/social/service/__init__.py`、`app/social/service/cache.py`
- Create: `app/social/router.py`
- Modify: `app/main.py`（include social router）
- Modify: `alembic/env.py`（import app.social.models）
- Create: 迁移文件（autogenerate 生成）
- Test: `tests/test_cache.py`（基础两块）
- Create: `docs/Week3-Day2-学习笔记.md`

**Interfaces:**
- Consumes: `app.db.base.Base`、`app.db.deps.get_db`、`app.core.redis.get_redis_pool`
- Produces: `Shop` 模型（id/name/type_id/address/x/y）；`async def get_shop_detail(shop_id: int, db: AsyncSession, redis) -> dict | None`；`GET /api/v1/shops/{shop_id}` → 200 dict / 404

- [ ] **Step 1: 写失败测试 `tests/test_cache.py`（基础版）**

```python
# 缓存服务基础测试：miss→回源→写缓存→hit 不再查库
import asyncio
import json

from redis import asyncio as aioredis

from app.social.service.cache import get_shop_detail


class FakeShop:
    def __init__(self, id, name="测试商铺"):
        self.id = id
        self.name = name
        self.type_id = 1
        self.address = "测试路 1 号"
        self.x = 120.0
        self.y = 30.0


class FakeDb:
    """只实现 db.get(model, pk)，并计数。"""
    def __init__(self, shop=None):
        self.shop = shop
        self.calls = 0

    async def get(self, model, pk):
        self.calls += 1
        return self.shop if self.shop and self.shop.id == pk else None


def _redis_url():
    return "redis://127.0.0.1:6379/0"


async def _go_scenario(shop_id):
    redis = aioredis.from_url(_redis_url(), decode_responses=True)
    await redis.delete(f"shop:cache:{shop_id}", f"shop:lock:{shop_id}")
    try:
        db = FakeDb(FakeShop(shop_id))
        first = await get_shop_detail(shop_id, db, redis)
        calls_after_first = db.calls
        second = await get_shop_detail(shop_id, db, redis)
        calls_after_second = db.calls
        cached = await redis.get(f"shop:cache:{shop_id}")
        return first, calls_after_first, second, calls_after_second, cached
    finally:
        await redis.delete(f"shop:cache:{shop_id}", f"shop:lock:{shop_id}")
        await redis.aclose()


def test_cache_miss_reads_db_and_writes_cache():
    first, calls_after_first, second, calls_after_second, cached = asyncio.run(
        _go_scenario(93001)
    )
    assert first["name"] == "测试商铺"
    assert calls_after_first == 1          # 第一次回源
    assert json.loads(cached)["name"] == "测试商铺"   # 缓存已写入
    assert second["name"] == "测试商铺"
    assert calls_after_second == 1         # 第二次命中缓存，不再查库
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `.venv/bin/python -m pytest tests/test_cache.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.social'`

- [ ] **Step 3: 实现脚手架与基础缓存**

- `app/social/__init__.py`：`"""点评社交业务域（W3 起）。"""`
- `app/social/models.py`：

```python
"""社交域 ORM 模型（W3 Day2 起）。"""
from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Shop(Base):
    """商铺表（详情缓存的目标数据）。"""

    __tablename__ = "shop"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    type_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    x: Mapped[float | None] = mapped_column(Float, nullable=True)   # 经纬度（W4 GEO 用）
    y: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
```
- `app/social/service/__init__.py`：`"""社交域服务层。"""`
- `app/social/service/cache.py`（基础版，无三兄弟保护）：

```python
"""商铺详情缓存（Cache Aside 基础版）。"""
import json

from app.social.models import Shop

CACHE_TTL = 3600   # 基础 TTL（Task 4 改为随机）


async def get_shop_detail(shop_id: int, db, redis) -> dict | None:
    """读缓存；miss 则回源数据库并写缓存。"""
    key = f"shop:cache:{shop_id}"
    cached = await redis.get(key)
    if cached is not None:
        return json.loads(cached)

    shop = await db.get(Shop, shop_id)
    if shop is None:
        return None

    data = {
        "id": shop.id, "name": shop.name, "type_id": shop.type_id,
        "address": shop.address, "x": shop.x, "y": shop.y,
    }
    await redis.set(key, json.dumps(data), ex=CACHE_TTL)
    return data
```
- `app/social/router.py`：

```python
"""社交域路由（W3）：商铺详情。"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis_pool
from app.db.deps import get_db
from app.social.service.cache import get_shop_detail

router = APIRouter(prefix="/api/v1/shops", tags=["social"])


@router.get("/{shop_id}")
async def shop_detail(shop_id: int, db: AsyncSession = Depends(get_db)):
    """商铺详情（缓存三兄弟的实战点）。"""
    data = await get_shop_detail(shop_id, db, get_redis_pool())
    if data is None:
        raise HTTPException(status_code=404, detail="shop not found")
    return data
```
- `app/main.py`：`from app.social.router import router as social_router`，`app.include_router(social_router)`
- `alembic/env.py`：加 `import app.social.models  # noqa: F401`（与 auth/chat 并列）

- [ ] **Step 4: 生成并执行第三个迁移**

```bash
.venv/bin/alembic revision --autogenerate -m "create shop table" 2>&1 | tail -2
.venv/bin/alembic upgrade head 2>&1 | tail -2
docker exec realtimehub-mysql mysql -uapp -papppass realtimehub -e "SHOW TABLES;" 2>/dev/null
```
Expected: 新迁移文件生成并执行；表列表出现 `shop`

- [ ] **Step 5: 运行测试 → 通过**

Run: `.venv/bin/python -m pytest tests/test_cache.py -v`
Expected: PASS（1 passed）

- [ ] **Step 6: 手动验证（curl 两次 + redis 有值）**

```bash
docker exec realtimehub-mysql mysql -uapp -papppass realtimehub -e \
  "INSERT INTO shop (name, type_id, address, x, y) VALUES ('演示商铺', 1, '测试路1号', 120.0, 30.0);" 2>/dev/null
curl -s http://127.0.0.1:9080/api/v1/shops/1; echo
curl -s http://127.0.0.1:9080/api/v1/shops/1; echo
docker exec realtimehub-redis redis-cli GET shop:cache:1
```
Expected: 两次 JSON 相同；`GET shop:cache:1` 有值（TTL 3600）

- [ ] **Step 7: 写 `docs/Week3-Day2-学习笔记.md`（Cache Aside 概念/流程/验证）**

- [ ] **Step 8: 全量测试 + 提交**

```bash
.venv/bin/python -m pytest tests/ -q
git add app/social app/main.py alembic/env.py alembic/versions tests/test_cache.py docs/Week3-Day2-学习笔记.md
git commit -m "feat: shop detail with cache aside

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```
Expected: 23 passed

---

### Task 2: 防穿透——空值缓存 60s（Day 3）

**Files:**
- Modify: `app/social/service/cache.py`
- Modify: `tests/test_cache.py`（新增 1 个测试）
- Create: `docs/Week3-Day3-学习笔记.md`

**Interfaces:**
- Consumes: Task 1 的 `get_shop_detail`
- Produces: 行为变化——不存在的 shop 也会缓存空串（TTL 60s），重复请求不再查库

- [ ] **Step 1: 写失败测试**

```python
def test_missing_shop_caches_empty_string_and_skips_db():
    """不存在的 shop：首次回源查库，写入空串缓存；再次请求不再查库（防穿透）。"""
    async def go():
        redis = aioredis.from_url(_redis_url(), decode_responses=True)
        await redis.delete("shop:cache:93002", "shop:lock:93002")
        try:
            db = FakeDb(None)                       # 数据库里没有这条
            first = await get_shop_detail(93002, db, redis)
            assert first is None
            assert await redis.get("shop:cache:93002") == ""   # 空值缓存
            ttl = await redis.ttl("shop:cache:93002")
            assert 0 < ttl <= 60
            calls_after_first = db.calls
            second = await get_shop_detail(93002, db, redis)
            assert second is None
            assert db.calls == calls_after_first    # 第二次没查库
        finally:
            await redis.delete("shop:cache:93002", "shop:lock:93002")
            await redis.aclose()
    asyncio.run(go())
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `.venv/bin/python -m pytest tests/test_cache.py::test_missing_shop_caches_empty_string_and_skips_db -v`
Expected: FAIL（`redis.get` 为 None 而非 ""，或第二次仍查库）

- [ ] **Step 3: 修改 `app/social/service/cache.py`**

新增常量 `NULL_TTL = 60`；在 `cached is not None` 分支里区分空串：`if cached == "": return None`；`shop is None` 时 `await redis.set(key, "", ex=NULL_TTL); return None`。

- [ ] **Step 4: 运行测试，确认通过**

Run: `.venv/bin/python -m pytest tests/test_cache.py -v`
Expected: PASS（2 passed）

- [ ] **Step 5: 写 `docs/Week3-Day3-学习笔记.md`（穿透原理/空值缓存/60s 取舍）**

- [ ] **Step 6: 提交**

```bash
git add app/social/service/cache.py tests/test_cache.py docs/Week3-Day3-学习笔记.md
git commit -m "fix: cache empty value for missing shop to prevent penetration

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: 防击穿——互斥锁 + 50ms 重试（Day 4）

**Files:**
- Modify: `app/social/service/cache.py`
- Modify: `tests/test_cache.py`（新增 1 个并发测试）
- Create: `docs/Week3-Day4-学习笔记.md`

**Interfaces:**
- Consumes: Task 2 的 `get_shop_detail`
- Produces: 行为变化——缓存重建走 `shop:lock:{id}` 互斥（NX EX 10）；未抢到锁的请求 50ms 间隔重试读缓存（最长 1s），超时降级直查 DB 且不写缓存

- [ ] **Step 1: 写失败测试（并发 20 个，DB 只查 1 次）**

```python
class SlowFakeDb(FakeDb):
    """回源慢 20ms：放大并发窗口，验证只有一个请求重建缓存。"""
    async def get(self, model, pk):
        await asyncio.sleep(0.02)
        return await super().get(model, pk)


def test_concurrent_misses_only_one_db_query():
    async def go():
        redis = aioredis.from_url(_redis_url(), decode_responses=True)
        await redis.delete("shop:cache:93003", "shop:lock:93003")
        try:
            db = SlowFakeDb(FakeShop(93003))
            results = await asyncio.gather(
                *[get_shop_detail(93003, db, redis) for _ in range(20)]
            )
            assert all(r and r["id"] == 93003 for r in results)
            assert db.calls == 1                       # 互斥锁：只回源一次
            assert await redis.exists("shop:lock:93003") == 0  # 锁已释放
        finally:
            await redis.delete("shop:cache:93003", "shop:lock:93003")
            await redis.aclose()
    asyncio.run(go())
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `.venv/bin/python -m pytest tests/test_cache.py::test_concurrent_misses_only_one_db_query -v`
Expected: FAIL（`db.calls` 远大于 1）

- [ ] **Step 3: 修改 `app/social/service/cache.py` 实现互斥重建**

参数（spec 固定）：`LOCK_TTL = 10`、`LOCK_RETRY_INTERVAL = 0.05`、`LOCK_RETRY_TIMEOUT = 1.0`。
逻辑：miss 后生成随机 `token = uuid4().hex`，`got = await redis.set(lock_key, token, nx=True, ex=LOCK_TTL)`；
- 抢到：`try: 回源+写缓存 finally:` 释放时**先 GET 对比**：值等于自己的 token 才 `DELETE`（防误删别人的锁；更完整的 Lua 原子释放留到 W6 分布式锁任务）
- 没抢到：循环 `await asyncio.sleep(LOCK_RETRY_INTERVAL)` 重读缓存，累计满 `LOCK_RETRY_TIMEOUT` 即停；读到即返回；超时则直查 DB 返回（**不写缓存**，注释说明"降级时不自建缓存，避免多个降级请求重复重建"）

- [ ] **Step 4: 运行测试，确认通过**

Run: `.venv/bin/python -m pytest tests/test_cache.py -v`
Expected: PASS（3 passed）

- [ ] **Step 5: 写 `docs/Week3-Day4-学习笔记.md`（击穿原理/锁参数/为什么不加锁直接查库会崩）**

- [ ] **Step 6: 提交**

```bash
git add app/social/service/cache.py tests/test_cache.py docs/Week3-Day4-学习笔记.md
git commit -m "feat: mutex lock to prevent cache breakdown

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: 防雪崩——随机 TTL + 收尾（Day 5）

**Files:**
- Modify: `app/social/service/cache.py`
- Modify: `tests/test_cache.py`（新增 1 个 TTL 分布测试）
- Create: `docs/Week3-Day5-学习笔记.md`

**Interfaces:**
- Consumes: Task 3 的互斥重建
- Produces: 正常缓存 TTL = `3600 + random.randint(0, 300)`；写缓存路径统一走该函数

- [ ] **Step 1: 写失败测试**

```python
def test_cache_ttl_is_randomized():
    """正常缓存 TTL 应在 [3600, 3900] 区间（3600+random(0,300)）。"""
    async def go():
        redis = aioredis.from_url(_redis_url(), decode_responses=True)
        ttls = []
        try:
            for i in range(5):
                sid = 94000 + i
                await redis.delete(f"shop:cache:{sid}", f"shop:lock:{sid}")
                db = FakeDb(FakeShop(sid))
                await get_shop_detail(sid, db, redis)
                ttls.append(await redis.ttl(f"shop:cache:{sid}"))
        finally:
            for i in range(5):
                sid = 94000 + i
                await redis.delete(f"shop:cache:{sid}", f"shop:lock:{sid}")
            await redis.aclose()
        assert all(3600 <= t <= 3900 for t in ttls)
        assert len(set(ttls)) > 1        # 5 个 TTL 不应全相同（随机生效）
    asyncio.run(go())
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `.venv/bin/python -m pytest tests/test_cache.py::test_cache_ttl_is_randomized -v`
Expected: FAIL（当前固定 3600，`len(set(ttls)) == 1`）

- [ ] **Step 3: 修改 `app/social/service/cache.py`**

```python
import random
def _cache_ttl() -> int:
    """防雪崩：TTL = 3600 + 随机(0,300) 秒，打散过期时间。"""
    return 3600 + random.randint(0, 300)
```
写缓存处改用 `ex=_cache_ttl()`。

- [ ] **Step 4: 运行测试，确认通过**

Run: `.venv/bin/python -m pytest tests/test_cache.py -v`
Expected: PASS（4 passed）

- [ ] **Step 5: 全量收尾验证**

```bash
.venv/bin/python -m pytest tests/ -q        # 期望 26 passed（22 + 4）
curl -s http://127.0.0.1:9080/api/v1/shops/1; echo
docker exec realtimehub-redis redis-cli TTL shop:cache:1
```
Expected: 接口 200；TTL 落在 [3600, 3900]

- [ ] **Step 6: 写 `docs/Week3-Day5-学习笔记.md`（雪崩原理/随机 TTL/三兄弟总览表/W3 周总结：4 条 commit 演进故事）**

- [ ] **Step 7: 提交 + 推送（重试）**

```bash
git add app/social/service/cache.py tests/test_cache.py docs/Week3-Day5-学习笔记.md
git commit -m "feat: randomized ttl to prevent cache avalanche

Co-Authored-By: Claude Code <noreply@anthropic.com>"
for i in 1 2 3 4; do
  out=$(timeout 60 git push 2>&1); rc=$?
  echo "[推送 $i] rc=$rc | $(echo "$out" | tail -1)"
  echo "$out" | grep -q "main -> main" && break
  sleep 3
done
```
