# W5：秒杀基础 + Lua 原子 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建优惠券/秒杀券/订单模型；先亲手复现"非原子下单会超卖"；再用 Lua 原子脚本（查库存→判重→扣减→标记）实现 `POST /api/v1/vouchers/seckill/{id}` 同步下单——雪花订单号、DB 唯一索引兜底一人一单、乐观锁扣库存、并发测试证明不超卖。

**Architecture:** 新建 `app/seckill/` 域（models / service / router / lua）；`app/core/snowflake.py` 生成订单号；库存预热到 `seckill:stock:{vid}`，已购集合 `seckill:order:{vid}`；Lua 由 `service` 通过 redis `eval` 执行；DB 事务内"条件扣库存 + 插订单"，失败反向补偿 Redis。

**Tech Stack:** FastAPI、SQLAlchemy async、Redis Lua、Alembic、pytest（asyncio.run）。

**Spec:** `docs/superpowers/specs/2026-12-04-realtimehub-architecture-design.md`（§4.2 key、§5.4 秒杀、§6 W5）

## Global Constraints

- 环境同前：VM `/home/tanbo/realtimehub`；`.venv/bin/python`；代理 + `sync`；中文注释；每 Task 独立 commit + 文档；推送失败重试；既有 58 个测试保持全绿
- Lua 参数固定：`KEYS[1]=seckill:stock:{id}`、`KEYS[2]=seckill:order:{id}`、`ARGV[1]=user_id`；返回 0=成功 / -1=售罄 / -2=已购
- 订单表唯一索引 `(user_id, voucher_id)` 名为 `uq_order_user_voucher`（一人一单 DB 兜底）
- 库存不在 Redis/DB 出现负数；测试用独立 voucher（uuid 后缀）避免污染演示数据
- W5 下单为**同步写库**（Stream 异步削峰是 W6，不属本计划）

## Review Focus

- 并发不超卖：N 个不同用户并发抢 stock=M（N>M）→ 恰好 M 单、DB/Redis 库存均为 0 不为负 → Task 5 并发测试
- 一人一单：同一用户并发两次只成功一次（Lua SISMEMBER + DB 唯一索引双保险）→ Task 5 并发测试
- 补偿：Lua 成功后 DB 失败（唯一冲突/乐观锁 rowcount=0/连接错误）必须 `INCR` 回库存 + `SREM` 撤已购 → Task 4 补偿测试
- 错误映射：已购 409、售罄 410、未开始/已结束 400 → Task 3 路由测试
- 时间窗：`seckill_voucher.begin_time/end_time` 之外拒绝 → Task 3 测试
- 雪花 ID：高并发下唯一且随调用单调 → Task 2 测试

---

### Task 1: 秒杀三表 + 预热脚本 + "亲眼看到超卖"（Day1）

**Files:**
- Create: `app/seckill/__init__.py`、`app/seckill/models.py`
- Create: 迁移（autogenerate，先于任何 pytest）
- Create: `scripts/seed_seckill.py`、`scripts/oversell_demo.py`
- Create: `docs/Week5-Day1-学习笔记.md`

**Interfaces:**
- Produces: `Voucher(id, shop_id, title, price, stock, type, created_at)`；`SeckillVoucher(voucher_id PK, begin_time, end_time)`；`Order(id BIGINT PK, user_id, voucher_id, order_no, status, created_at)` + 唯一索引 `uq_order_user_voucher`；`seed_seckill` 打印 voucher_id 并预热 `seckill:stock:{id}`
- `scripts/oversell_demo.py`：纯 Redis 非原子流程（GET→sleep→DECR）100 并发 → 打印最终库存（预期为负）

- [ ] **Step 1: 模型 + 迁移（先迁移后测试，W3/W4 教训）**

models 要点：`Order.id: BigInteger PK（雪花值，非自增）`；`Order.__table_args__ = (UniqueConstraint("user_id","voucher_id", name="uq_order_user_voucher"),)`；`voucher.stock` 默认 0。
autogenerate → 检查含 3 张 create_table 与唯一索引 → `upgrade head` → `rh_scratch` 空库链验证。

- [ ] **Step 2: 预热脚本 `scripts/seed_seckill.py`**

建 1 张演示券（stock=100，seckill_voucher 时间 now-1h ~ now+2h），`redis.set(f"seckill:stock:{vid}", stock)`，`redis.delete(f"seckill:order:{vid}")`，打印 id。幂等：按 title 查重。

- [ ] **Step 3: 非原子演示 `scripts/oversell_demo.py`**

```python
# 模拟非原子下单：读库存 → 判断 → 扣减（期间可插入其他命令）
async def buy(redis, key, user):
    stock = int(await redis.get(key) or 0)
    await asyncio.sleep(0.001)          # 放大竞态窗口
    if stock > 0:
        await redis.decr(key)
        wins.append(user)

# 100 并发 → 最终库存 = 初始 - 成功数；初始 10，预期库存为负
```
运行并截图输出（记录在 Day1 文档）：**非原子流程库存变负 ⇒ 超卖**。

- [ ] **Step 4: Day1 文档 + 全量测试 + 提交**

```bash
.venv/bin/python -m pytest tests/ -q          # 保持 58 passed
git add app/seckill/__init__.py app/seckill/models.py alembic/versions scripts/seed_seckill.py scripts/oversell_demo.py docs/Week5-Day1-学习笔记.md
git commit -m "feat: seckill tables, stock warmup and oversell demo

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 2: 雪花 ID + Lua 脚本（Day2 + Day4 基础件）

**Files:**
- Create: `app/core/snowflake.py`
- Create: `app/seckill/lua/seckill.lua`
- Test: `tests/test_snowflake.py`、`tests/test_seckill_lua.py`
- Create: `docs/Week5-Day2-学习笔记.md`

**Interfaces:**
- Produces: `class Snowflake(machine_id: int = 1, epoch_ms: int = 1700000000000)`、`next_id() -> int`、模块级 `next_order_id() -> int`
- `seckill.lua`：`KEYS[1]` stock、`KEYS[2]` bought-set、`ARGV[1]` user_id；返回 0/-1/-2（语义见 Global Constraints）
- Produces: `app/seckill/service.py` 内 `_load_script(redis)`（EVALSHA + NOSCRIPT 回退 EVAL）

- [ ] **Step 1: 雪花测试（红）**

```python
# tests/test_snowflake.py
from app.core.snowflake import Snowflake

def test_ids_unique_and_monotonic():
    sf = Snowflake(machine_id=1)
    ids = [sf.next_id() for _ in range(10_000)]
    assert len(set(ids)) == 10_000
    assert ids == sorted(ids)

def test_different_machines_do_not_collide():
    a, b = Snowflake(machine_id=1), Snowflake(machine_id=2)
    assert a.next_id() != b.next_id()
```
`pytest tests/test_snowflake.py -q` → ImportError（红）。实现 41/10/12 位结构（时间戳相对 epoch + machine_id 左移 12 + 序列；同毫秒序列溢出则等待下一毫秒）。

- [ ] **Step 2: Lua 语义测试（红）**

```python
# tests/test_seckill_lua.py —— 直接对真实 Redis 调脚本
import asyncio, uuid
from redis import asyncio as aioredis
from pathlib import Path

LUA = (Path(__file__).resolve().parents[1] / "app/seckill/lua/seckill.lua").read_text(encoding="utf-8")

def _keys(vid):
    return f"seckill:stock:{vid}", f"seckill:order:{vid}"

def test_lua_codes_and_effects():
    async def go():
        r = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        vid = f"t{uuid.uuid4().hex[:8]}"
        stock, bought = _keys(vid)
        await r.set(stock, 1); await r.delete(bought)
        try:
            assert await r.eval(LUA, 2, stock, bought, "100") == 0    # 成功
            assert await r.get(stock) == "0"
            assert await r.sismember(bought, "100") == 1
            assert await r.eval(LUA, 2, stock, bought, "101") == -1   # 售罄
            await r.set(stock, 5)
            assert await r.eval(LUA, 2, stock, bought, "100") == -2   # 已购
        finally:
            await r.delete(stock, bought); await r.aclose()
    asyncio.run(go())
```
红灯后实现 `seckill.lua`（文件内容即 Global Constraints 语义）。

- [ ] **Step 3: 绿灯 + Day2 文档 + 提交**

```bash
.venv/bin/python -m pytest tests/test_snowflake.py tests/test_seckill_lua.py -v   # PASS
.venv/bin/python -m pytest tests/ -q
git add app/core/snowflake.py app/seckill/lua/seckill.lua tests/test_snowflake.py tests/test_seckill_lua.py docs/Week5-Day2-学习笔记.md
git commit -m "feat: snowflake ids and seckill lua script

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 3: 秒杀接口（同步下单，Day3）

**Files:**
- Create: `app/seckill/service.py`、`app/seckill/router.py`、`app/seckill/schemas.py`（可选）
- Modify: `app/main.py`（挂载 seckill router）
- Test: `tests/test_seckill_api.py`
- Create: `docs/Week5-Day3-学习笔记.md`

**Interfaces:**
- Produces: `class SeckillError(Exception)` 子类型 `SoldOut` / `AlreadyBought` / `NotActive`；`async def seckill(voucher_id:int, user_id:int, db, redis) -> dict`（`{"order_id":int,"order_no":str,"status":"created"}`）
- 路由：`POST /api/v1/vouchers/seckill/{voucher_id}`（登录）→ 200 / 409 已购 / 410 售罄 / 400 不在活动期

- [ ] **Step 1: API 测试（红）** `tests/test_seckill_api.py`

用 client 夹具 + session_factory：
```python
# 准备 voucher+seckill_voucher+Redis 预热 → 调接口 → 断言
# 用例：
def test_seckill_success_creates_order(...)        # 200，DB 订单 1 行，stock 减 1
def test_seckill_duplicate_returns_409(...)       # 二次调用 409 "already purchased"
def test_seckill_sold_out_returns_410(...)        # 库存 0 → 410
def test_seckill_not_active_returns_400(...)      # 时间窗外 → 400
```
（路由测试需要 Redis 池：测试内 `await init_redis_pool()` / `finally await close_redis_pool()`。）

- [ ] **Step 2: 实现 service + router**

流程：
1. 读 `seckill_voucher` 校时间窗（不在 → NotActive）
2. `_load_script` → `evalsha`（NOSCRIPT 回退 `eval`）→ 0/-1/-2
3. Lua 成功后 **DB 事务**：`UPDATE voucher SET stock = stock - 1 WHERE id=?`（Task3 先普通扣减）+ `INSERT order(id=next_order_id(), ..., status='created', order_no=str(id))`
4. 任何 DB 失败：`INCR` 回 stock + `SREM` 撤已购 → 抛出（IntegrityError → AlreadyBought）
5. 返回订单信息

- [ ] **Step 3: 绿灯 + Day3 文档 + 提交**

```bash
.venv/bin/python -m pytest tests/test_seckill_api.py -v   # 4 passed
.venv/bin/python -m pytest tests/ -q
git add app/seckill/service.py app/seckill/router.py app/main.py tests/test_seckill_api.py docs/Week5-Day3-学习笔记.md
git commit -m "feat: sync seckill endpoint with lua gate

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 4: 乐观锁扣库存 + 补偿（Day4）

**Files:**
- Modify: `app/seckill/service.py`
- Test: `tests/test_seckill_api.py`（补 1 个补偿用例）+ `tests/test_seckill_compensation.py`
- Create: `docs/Week5-Day4-学习笔记.md`

**Interfaces:**
- Produces: DB 扣减改为 `UPDATE voucher SET stock=stock-1 WHERE id=? AND stock>0`；`rowcount==0` → 视为售罄：补偿 Redis（`INCR`+`SREM`）并抛 `SoldOut`
- 补偿函数 `async def _compensate(redis, stock_key, bought_key, user_id)`

- [ ] **Step 1: 补偿测试（红）**

```python
# tests/test_seckill_compensation.py —— DB 失败（patch service 的会话/用假 db）后：
# Redis 库存回滚 +1、已购集合不含该用户；DB 无订单
def test_db_failure_compensates_redis(session_factory): ...
```
（实现方式：monkeypatch `service.AsyncSessionLocal`/或注入 failing session factory，让 INSERT 抛错。）

- [ ] **Step 2: 实现乐观锁 + 补偿 → 绿灯**

- [ ] **Step 3: Day4 文档（乐观锁原理 + 雪花 ID 为什么不用自增）+ 提交**

```bash
git add app/seckill/service.py tests/test_seckill_api.py tests/test_seckill_compensation.py docs/Week5-Day4-学习笔记.md
git commit -m "feat: optimistic stock update and redis compensation

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 5: 并发验收 + 压测基础（Day5）

**Files:**
- Create: `tests/test_voucher.py`（并发不超卖 + 一人一单 + 订单数=库存数）
- Create: `docs/Week5-Day5-学习笔记.md`

- [ ] **Step 1: 并发测试（先写断言再跑）**

```python
# tests/test_voucher.py
def test_no_oversell_under_concurrency(session_factory):
    # stock=5；20 个不同用户并发 seckill → 成功 5、订单 5、DB/Redis stock==0
def test_one_order_per_user(session_factory):
    # stock=10；同一用户并发 5 次 → 成功 1、订单 1、其余 AlreadyBought
```
（每个并发任务独立 `AsyncSessionLocal`/session_factory 会话；Redis 用独立 voucher id。）

- [ ] **Step 2: 运行 + 检查关键指标**

```bash
.venv/bin/python -m pytest tests/test_voucher.py -v
.venv/bin/python -m pytest tests/ -q          # 预期 58 + 新增全部通过
docker exec realtimehub-mysql mysql -uapp -papppass realtimehub -e "SELECT COUNT(*) FROM \`order\`;" 2>/dev/null
docker exec realtimehub-redis redis-cli GET seckill:stock:<测试vid>   # 不为负
```

- [ ] **Step 3: Day5 文档（artillery 基本配置说明——仓库根目录已有 artillery_test.yml；100 并发结果；"不用 Lua 为什么会超卖"口述稿）+ 提交 + 推送**

```bash
git add tests/test_voucher.py docs/Week5-Day5-学习笔记.md
git commit -m "test: seckill concurrency and one-order-per-user

Co-Authored-By: Claude Code <noreply@anthropic.com>"
for i in 1 2 3 4; do out=$(timeout 60 git push 2>&1); rc=$?; echo "[推送 $i] rc=$rc | $(echo "$out" | tail -1)"; echo "$out" | grep -q "main -> main" && break; sleep 3; done
sync
```
