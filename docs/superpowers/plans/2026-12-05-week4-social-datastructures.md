# W4 Day 1-2：ZSET 点赞 + Set 关注（数据结构）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用 ZSET 实现点评点赞与排行榜、用 Set 实现关注/取关/共同关注；每条能力配测试与独立提交。

**Architecture:** 扩展 `app/social/` 域：models 增加 Blog / Follow（第四个迁移）；service 增加 `like_service.py`、`follow_service.py`；router 增加 `/api/v1/blogs*`、`/api/v1/follows*`；Redis key：`blog:liked:{blogId}`（ZSET，score=时间戳）、`follow:{userId}`（Set）。

**Tech Stack:** FastAPI、SQLAlchemy async、redis.asyncio、Alembic、pytest（asyncio.run 风格）。

**Spec:** `docs/superpowers/specs/2026-12-04-realtimehub-architecture-design.md`（§4.2 Redis Key、§6 W4 里程碑）

## Global Constraints

- 环境同前：VM `/home/tanbo/realtimehub`，`.venv/bin/python`；uv/pip/git 需代理（v2rayN 运行中）；关键写入后 `sync`
- Redis key 命名严格按 spec：`blog:liked:{blogId}`、`follow:{userId}`；分数用**毫秒时间戳**（同一毫秒内多人点赞时用 `time.time()*1000 + 序号` 兜底可省）
- 写接口一律要求登录（复用 `app/auth/deps.py::get_current_user`）
- 测试数据用 uuid（phone/nickname/内容），不清理应用库既有演示数据
- 中文注释；每 Task 独立 commit（信息英文 + 空行 + `Co-Authored-By: Claude Code <noreply@anthropic.com>`）；推送失败重试
- 既有 38 个测试保持全绿

## Review Focus

- 点赞的幂等性：同一用户重复点赞不应累加 ZSET 成员 / liked_count 不应无限增长 → Task 2 测试重复点赞
- 取消点赞未点过：ZREM 返回 0，liked_count 不得减成负数 → Task 2 测试
- 排行榜顺序：ZREVRANGE（分数高=新在前）；同一毫秒点赞的并列处理不做额外排序 → Task 2 断言顺序
- 关注自己：应被拒绝（400）→ Task 3 测试
- 共同关注含自己：SINTER 结果需排除请求者本人 → Task 3 测试

---

### Task 1: Blog / Follow 模型 + 第四迁移

**Files:**
- Modify: `app/social/models.py`（新增 Blog / Follow）
- Modify: `alembic/env.py` 无需改（social 已导入）
- Create: 迁移（autogenerate）
- Test: `tests/test_social_models.py`

**Interfaces:**
- Produces: `Blog(id, user_id, shop_id, content, liked_count, created_at)`；`Follow(user_id, follow_id)` 联合主键 `pk_follow`；表 `blog`、`follow`
- 注意：本库已有测试 `create_all` 的历史，**迁移后先验证空库链**（`rh_scratch` + `DATABASE_URL=... alembic upgrade head` 应含新表）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_social_models.py —— 模型可插入与约束
import asyncio, uuid
from sqlalchemy.exc import IntegrityError
from app.auth.models import User
from app.core.security import hash_password
from app.social.models import Blog, Follow


def _phone(): return "13" + str(uuid.uuid4().int)[:9]


def test_blog_and_follow_insert(session_factory):
    async def go():
        async with session_factory() as db:
            u1 = User(phone=_phone(), password_hash=hash_password("x"), nickname="a"+uuid.uuid4().hex[:6])
            u2 = User(phone=_phone(), password_hash=hash_password("x"), nickname="b"+uuid.uuid4().hex[:6])
            db.add_all([u1, u2]); await db.commit(); await db.refresh(u1); await db.refresh(u2)
            blog = Blog(user_id=u1.id, content="好吃", liked_count=0)
            db.add(blog); await db.commit(); await db.refresh(blog)
            assert blog.id is not None
            db.add(Follow(user_id=u1.id, follow_id=u2.id)); await db.commit()
            # 重复关注 → 主键冲突
            db.add(Follow(user_id=u1.id, follow_id=u2.id))
            try:
                await db.commit(); assert False, "应触发 IntegrityError"
            except IntegrityError:
                await db.rollback()
    asyncio.run(go())
```

- [ ] **Step 2: 红灯**：`pytest tests/test_social_models.py -v` → ImportError（Blog 未定义）
- [ ] **Step 3: 在 `app/social/models.py` 追加模型**

```python
class Blog(Base):
    __tablename__ = "blog"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    shop_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    liked_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class Follow(Base):
    __tablename__ = "follow"
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, nullable=False)
    follow_id: Mapped[int] = mapped_column(Integer, primary_key=True, nullable=False)
```
（Text 需从 sqlalchemy 导入。）

- [ ] **Step 4: 生成并执行迁移 + 空库链验证**

```bash
.venv/bin/alembic revision --autogenerate -m "create blog and follow tables" 2>&1 | tail -2
.venv/bin/alembic upgrade head 2>&1 | tail -1
# 空库链验证（权限需先 GRANT）
docker exec realtimehub-mysql mysql -uroot -prootpass -e "DROP DATABASE IF EXISTS rh_scratch; CREATE DATABASE rh_scratch; GRANT ALL ON rh_scratch.* TO \"app\"@\"%\";" 2>/dev/null
DATABASE_URL="mysql+aiomysql://app:apppass@127.0.0.1:3307/rh_scratch" .venv/bin/alembic upgrade head 2>&1 | tail -1
docker exec realtimehub-mysql mysql -uapp -papppass rh_scratch -e "SHOW TABLES;" 2>/dev/null
docker exec realtimehub-mysql mysql -uroot -prootpass -e "DROP DATABASE rh_scratch;" 2>/dev/null
```
Expected: 表列表含 blog/follow。

- [ ] **Step 5: 绿灯 + 提交（模型与迁移；Day1 文档在 Task 2 一起写）**

```bash
.venv/bin/python -m pytest tests/test_social_models.py -v   # PASS
git add app/social/models.py alembic/versions tests/test_social_models.py
git commit -m "feat: blog and follow models with migration

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 2: 点赞与排行榜（ZSET）

**Files:**
- Create: `app/social/service/like_service.py`
- Modify: `app/social/router.py`
- Test: `tests/test_like.py`

**Interfaces:**
- Produces:
  - `async def like_blog(blog_id:int, user_id:int, db, redis) -> int`（返回最新点赞数；幂等）
  - `async def unlike_blog(blog_id:int, user_id:int, db, redis) -> int`
  - `async def blog_like_ranking(blog_id:int, redis, top:int=10) -> list[dict]`（按分数高→低，返回 `[{"user_id":int,"score":float}]`）
  - 路由：`POST /api/v1/blogs/{blog_id}/like`、`POST /api/v1/blogs/{blog_id}/unlike`、`GET /api/v1/blogs/{blog_id}/likes?top=10`（like/unlike 需登录）

- [ ] **Step 1: 写失败测试（含 Review Focus 的幂等/未点取消/排行顺序）**

```python
# tests/test_like.py —— ZSET 点赞语义（真实 Redis + FakeDb/真实 DB 二选一：这里用真实 DB）
import asyncio, uuid
from redis import asyncio as aioredis
from sqlalchemy import select
from app.auth.models import User
from app.core.security import hash_password
from app.social.models import Blog
from app.social.service.like_service import blog_like_ranking, like_blog, unlike_blog

ZSET = "blog:liked:{bid}"
def _phone(): return "13" + str(uuid.uuid4().int)[:9]


def _seed(session_factory):
    async def go():
        async with session_factory() as db:
            users = [User(phone=_phone(), password_hash=hash_password("x"), nickname="l"+uuid.uuid4().hex[:6]) for _ in range(3)]
            db.add_all(users); await db.commit()
            for u in users: await db.refresh(u)
            blog = Blog(user_id=users[0].id, content="test", liked_count=0)
            db.add(blog); await db.commit(); await db.refresh(blog)
            return [u.id for u in users], blog.id
    return asyncio.run(go())


def test_like_is_idempotent_and_counts(session_factory):
    ids, bid = _seed(session_factory)
    async def go():
        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        await redis.delete(ZSET.format(bid=bid))
        try:
            async with session_factory() as db:
                c1 = await like_blog(bid, ids[0], db, redis)
                c2 = await like_blog(bid, ids[0], db, redis)   # 重复点赞
            assert c1 == 1 and c2 == 1                          # 幂等：计数不涨
            ranking = await blog_like_ranking(bid, redis, top=10)
            assert [r["user_id"] for r in ranking] == [ids[0]]
        finally:
            await redis.delete(ZSET.format(bid=bid)); await redis.aclose()
    asyncio.run(go())


def test_unlike_without_like_keeps_count_non_negative(session_factory):
    ids, bid = _seed(session_factory)
    async def go():
        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        await redis.delete(ZSET.format(bid=bid))
        try:
            async with session_factory() as db:
                c = await unlike_blog(bid, ids[0], db, redis)
            assert c == 0                                   # 不能减成负数
        finally:
            await redis.delete(ZSET.format(bid=bid)); await redis.aclose()
    asyncio.run(go())


def test_ranking_orders_by_score_desc(session_factory):
    ids, bid = _seed(session_factory)
    async def go():
        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        await redis.delete(ZSET.format(bid=bid))
        try:
            async with session_factory() as db:
                for uid in ids:                                  # 顺序点赞 → 后点的分数大
                    await like_blog(bid, uid, db, redis)
            ranking = await blog_like_ranking(bid, redis, top=10)
            assert [r["user_id"] for r in ranking] == [ids[2], ids[1], ids[0]]
        finally:
            await redis.delete(ZSET.format(bid=bid)); await redis.aclose()
    asyncio.run(go())
```

- [ ] **Step 2: 红灯**：`pytest tests/test_like.py -q` → ImportError
- [ ] **Step 3: 实现 `app/social/service/like_service.py`**

实现要点：
- `like_blog`：先 `ZADD NX`（Redis 6.2+/ZADD 返回新增个数；用 `zadd(key, {str(user_id): score}, nx=True)`）；**若 zadd 返回 0（已点过）→ 直接返回当前 likd_count（DB）**；新增时 `UPDATE blog SET liked_count = liked_count + 1`（SQLAlchemy `update()` + `func.count` 或读改写，注意并发：用 `liked_count = Blog.liked_count + 1` 原子表达式），返回新值（commit 后 select）。
- `unlike_blog`：`ZREM` 返回 1 才减 1（用 `Blog.liked_count - 1` 并 `case` 不低于 0，或先读后 max(0, n-1)）；返回当前值。
- `blog_like_ranking`：`ZREVRANGE key 0 top-1 WITHSCORES` → `[{"user_id": int(m), "score": float(s)}]`。
- score=`time.time()*1000`（同一毫秒多人时允许并列；测试顺序依赖点赞调用间隔，若不稳定可在测试中 sleep 0.002）。

- [ ] **Step 4: 路由（需登录）**

```python
# app/social/router.py 追加（文件头导入 get_current_user/User）
@router.post("/api/v1/blogs/{blog_id}/like")   # 注意：现有 router 已有 prefix="/api/v1/shops"，改用独立 router 或调整
```
**实现选择（二选一，取后者）**：社交 router 目前 `prefix="/api/v1/shops"`，blog/follow 路由请**新建 `app/social/social_router.py`**（无 prefix，路径写全 `/api/v1/blogs/...`、`/api/v1/follows/...`），并在 `main.py` 增加 include；shop 路由不动。

- [ ] **Step 5: 绿灯 + 手动验证（curl like 两次 + ZREVRANGE）**

```bash
TOKEN=$(.venv/bin/python -c "from app.core.security import create_access_token; print(create_access_token('11'))")
curl -s -X POST -H "Authorization: Bearer $TOKEN" http://127.0.0.1:9080/api/v1/blogs/1/like; echo
docker exec realtimehub-redis redis-cli ZREVRANGE blog:liked:1 0 -1 WITHSCORES
```
Expected: 计数 1；ZSET 有成员。

- [ ] **Step 6: 全量测试 + 提交 + Day1 文档（Week4-Day1：ZSET 概念/排行榜设计/幂等与计数一致性/验证）**

```bash
.venv/bin/python -m pytest tests/ -q
# 写 docs/Week4-Day1-学习笔记.md（含 Task1 的模型与迁移说明）
git add app/social/social_router.py app/social/router.py app/social/service/like_service.py app/main.py tests/test_like.py docs/Week4-Day1-学习笔记.md
git commit -m "feat: blog likes and ranking with zset

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 3: 关注 / 取关 / 共同关注（Set）

**Files:**
- Create: `app/social/service/follow_service.py`
- Modify: `app/social/social_router.py`（追加路由）
- Test: `tests/test_follow.py`

**Interfaces:**
- Produces:
  - `async def follow(user_id:int, target_id:int, db, redis) -> None`（自关注抛 ValueError；写 DB `follow` 表唯一约束兜底 + `SADD follow:{user_id} target_id`）
  - `async def unfollow(user_id:int, target_id:int, db, redis) -> None`
  - `async def common_follows(user_id:int, other_id:int, redis) -> list[int]`（`SINTER follow:{user} follow:{other}`，**排除 user_id 本人**，升序返回）
  - 路由：`POST /api/v1/follows/{target_id}`、`DELETE /api/v1/follows/{target_id}`、`GET /api/v1/follows/{other_id}/common`（需登录）

- [ ] **Step 1: 写失败测试（自关注 400 语义 / 共同关注排除自己）**

```python
# tests/test_follow.py
import asyncio, uuid
from redis import asyncio as aioredis
from app.auth.models import User
from app.core.security import hash_password
from app.social.service.follow_service import common_follows, follow, unfollow

def _phone(): return "13" + str(uuid.uuid4().int)[:9]
def _users(session_factory, n=3):
    async def go():
        async with session_factory() as db:
            us = [User(phone=_phone(), password_hash=hash_password("x"), nickname="f"+uuid.uuid4().hex[:6]) for _ in range(n)]
            db.add_all(us); await db.commit()
            for u in us: await db.refresh(u)
            return [u.id for u in us]
    return asyncio.run(go())


def test_follow_and_common(session_factory):
    a, b, c = _users(session_factory)
    async def go():
        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        await redis.delete(f"follow:{a}", f"follow:{b}")
        try:
            async with session_factory() as db:
                await follow(a, c, db, redis)
                await follow(b, c, db, redis)
            common = await common_follows(a, b, redis)
            assert c in common
        finally:
            await redis.delete(f"follow:{a}", f"follow:{b}"); await redis.aclose()
    asyncio.run(go())


def test_self_follow_rejected(session_factory):
    a, *_ = _users(session_factory, 1)
    async def go():
        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        async with session_factory() as db:
            try:
                await follow(a, a, db, redis)
                assert False, "应拒绝自关注"
            except ValueError:
                pass
        await redis.aclose()
    asyncio.run(go())


def test_unfollow_srem_and_db(session_factory):
    a, b, _ = _users(session_factory)
    async def go():
        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        await redis.delete(f"follow:{a}")
        try:
            async with session_factory() as db:
                await follow(a, b, db, redis)
                await unfollow(a, b, db, redis)
            assert await redis.sismember(f"follow:{a}", str(b)) == 0
        finally:
            await redis.delete(f"follow:{a}"); await redis.aclose()
    asyncio.run(go())
```

- [ ] **Step 2: 红灯** → ImportError
- [ ] **Step 3: 实现 follow_service + social_router 路由 + main.py 挂载**
  - `follow`：`if user_id == target_id: raise ValueError`；事务内 `INSERT follow`（捕获唯一冲突视为已关注，不报错），commit 后 `sadd`；`unfollow`：`DELETE follow` + `srem`。
  - `common_follows`：`sinter(follow:{user}, follow:{other})` → `[int(x) for x in res if int(x) != user_id]` 排序。
  - 路由把 ValueError 映射 400。
- [ ] **Step 4: 绿灯 + 手动验证**（两部分：`curl` 关注/取关；`docker exec redis-cli SMEMBERS follow:11`、`SINTER follow:11 follow:12`）
- [ ] **Step 5: 全量 + 提交 + Day2 文档（Week4-Day2：Set 关注/共同关注/自关注语义）**

```bash
git add app/social/service/follow_service.py app/social/social_router.py tests/test_follow.py docs/Week4-Day2-学习笔记.md
git commit -m "feat: follow and common-follow with redis set

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```
