# W4 Day 3-5：消费者组 + 聊天消息异步落库 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用 Redis Stream 消费者组把聊天消息落库从 WS 请求协程里剥离：独立消费者进程消费 `chat:{room}:stream` → 写 MySQL → XACK；重复投递靠唯一索引幂等；kill/重启消费者不丢不重。

**Architecture:** 新增 `app/chat/consumer.py`（独立进程，asyncio）；message 表加 `e_id` 列 + `(room_id, e_id)` 唯一索引（第五个迁移）；删除 `ws_recieve` 的同步落库；compose 增加 `chat-consumer` 服务（同镜像/同卷/同环境变量）。

**Tech Stack:** redis.asyncio、SQLAlchemy async、Alembic、pytest、Docker Compose。

**Spec:** `docs/superpowers/specs/2026-12-04-realtimehub-architecture-design.md`（§5.1、§5.4 削峰、§6 W4 里程碑、§9 风险 3）

## Global Constraints

- 环境同前：VM `/home/tanbo/realtimehub`；`.venv/bin/python`；uv/pip/git 需代理；关键写入后 `sync`
- 消费者组参数固定：group=`message_persist`，consumer=`worker-1`，`COUNT 10`，`BLOCK 5000`，组创建用 `MKSTREAM` 且容忍 `BUSYGROUP`
- 只有 `type == "comment"` 的事件落库（announcement 等跳过）
- XACK 必须在 DB commit **之后**（先落库再确认，宁可重复不可丢）
- 中文注释；每 Task 独立 commit + 文档；推送失败重试；既有 38 个测试保持全绿

## Review Focus

- at-least-once 重复投递：同一 e_id 二次处理不得产生第二行 → Task 2 测试（IntegrityError 捕获→rollback→返回 False）
- 消费者重启不丢：未 ACK 消息留在 Pending，重启后 XREADGROUP 以 consumer 名重投 → Task 3 验收（stop→发消息→start→补上）
- 只删同步落库、不破坏实时推送：WS 双客户端仍互相收到消息（实时路径不依赖 MySQL）→ Task 2 验证
- 组重复创建：重启时 XGROUP CREATE 抛 BUSYGROUP 必须被吞掉，否则进程退出 → Task 2 实现 + 重启验证（Task 3）
- 历史遗留行 e_id 为 NULL：唯一索引需允许多 NULL（MySQL 行为），迁移不设 NOT NULL → Task 2 迁移

---

### Task 1: 命令行练消费者组（Day3，无代码）

**Files:**
- Create: `docs/Week4-Day3-学习笔记.md`

- [ ] **Step 1: 按脚本在 redis-cli 实操并记录输出**

```bash
docker exec -it realtimehub-redis redis-cli
# 1) 建组（从 0 开始消费已有历史，便于实验）
XGROUP CREATE chat:1:stream g1 0 MKSTREAM
# 2) 消费者 A 读 2 条（假设组内已有消息；可先用 WS 发几条）
XREADGROUP GROUP g1 c1 COUNT 2 STREAMS chat:1:stream >
# 3) 不动 ACK，直接看 Pending
XPENDING chat:1:stream g1
# 4) 另开窗口：消费者 B 读
XREADGROUP GROUP g1 c2 COUNT 2 STREAMS chat:1:stream >
# 5) ACK 其中一条后再次查看 Pending（观察 pending 减少）
XACK chat:1:stream g1 <上面看到的某个 ID>
XPENDING chat:1:stream g1
```

- [ ] **Step 2: 写 `docs/Week4-Day3-学习笔记.md`**：记录命令输出、解释 `>` 与普通 ID 的区别、Pending List 的"认领"语义、为什么先 ACK 会丢消息。
- [ ] **Step 3: 提交**

```bash
git add docs/Week4-Day3-学习笔记.md
git commit -m "W4 Day 3: consumer group practice notes

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 2: 消费者进程 + 迁移 + 删除同步落库（Day4）

**Files:**
- Modify: `app/chat/models.py`（Message 加 `e_id` 列）
- Create: 迁移（autogenerate 后检查是否生成 e_id + 唯一索引）
- Create: `app/chat/consumer.py`
- Modify: `app/chat/ws/stream.py`（删除同步落库块与相关 import）
- Modify: `docker-compose.yml`（新增 chat-consumer 服务）
- Test: `tests/test_consumer_persist.py`

**Interfaces:**
- Produces:
  - `Message.e_id: str | None`（源 Stream 事件 ID）
  - `async def persist_event(db, room_id: str, event: dict) -> bool`：comment → 插入；重复 e_id / 非 comment → False
  - `async def consume_room(redis, session_factory, room: str, group="message_persist", consumer="worker-1")`
  - `python -m app.chat.consumer` 入口（对 chat:1/2/3 各起一个消费循环）

- [ ] **Step 1: 写失败测试 `tests/test_consumer_persist.py`**

```python
# 单元测试：persist_event 的幂等与过滤
import asyncio, uuid
from sqlalchemy import func, select
from app.chat.consumer import persist_event
from app.chat.models import Message

def _room(): return f"w4room:{uuid.uuid4().hex[:8]}"

def test_comment_event_persisted(session_factory):
    async def go():
        async with session_factory() as db:
            ok = await persist_event(db, _room(), {"uname": "alice", "msg": "hi", "type": "comment", "e_id": "1-0"})
            assert ok is True
            cnt = await db.scalar(select(func.count()).select_from(Message).where(Message.e_id == "1-0"))
            assert cnt == 1
    asyncio.run(go())

def test_duplicate_event_ignored(session_factory):
    async def go():
        room = _room()
        async with session_factory() as db:
            assert await persist_event(db, room, {"uname": "a", "msg": "x", "type": "comment", "e_id": "2-0"}) is True
            assert await persist_event(db, room, {"uname": "a", "msg": "x", "type": "comment", "e_id": "2-0"}) is False
            cnt = await db.scalar(select(func.count()).select_from(Message).where(Message.room_id == room))
            assert cnt == 1
    asyncio.run(go())

def test_non_comment_event_skipped(session_factory):
    async def go():
        room = _room()
        async with session_factory() as db:
            assert await persist_event(db, room, {"msg": "alice connected", "type": "announcement", "e_id": "3-0"}) is False
            cnt = await db.scalar(select(func.count()).select_from(Message).where(Message.room_id == room))
            assert cnt == 0
    asyncio.run(go())
```

- [ ] **Step 2: 红灯**：`pytest tests/test_consumer_persist.py -q` → ImportError（consumer 不存在）
- [ ] **Step 3: 模型加 `e_id` + 迁移**

```python
# Message 追加
e_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
# 唯一索引在迁移里显式创建：
# op.create_index("uq_message_room_eid", "message", ["room_id", "e_id"], unique=True)
```
先 autogenerate，再**人工检查迁移**：确保包含 `add_column e_id` 与唯一索引；若 autogenerate 未生成索引，手工补 `op.create_index(...)`。
执行：`alembic upgrade head` + 空库链冒烟（同 W4 Plan A Task1 Step4 的 rh_scratch 流程，表含 message.e_id）。

- [ ] **Step 4: 实现 `app/chat/consumer.py`**

要点：
- `persist_event(db, room_id, event)`：`if event.get("type") != "comment": return False`；构造 `Message(room_id=room_id, username=event.get("uname") or "unknown", content=str(event.get("msg", "")), e_id=event.get("e_id"))`；`try commit except IntegrityError: rollback; return False`；True。
- `consume_room`：`try XGROUP CREATE {room}:stream group 0 MKSTREAM except (BUSYGROUP) pass`；循环 `xreadgroup(GROUP group consumer, streams={key: ">"}, count=10, block=5000)`；对每个 `(e_id, fields)`：`fields["e_id"] = e_id`；`async with session_factory() as db: await persist_event(db, room, fields)`；随后 `xack(key, group, e_id)`（commit 之后再 ack）。
- `main()`：`asyncio.gather(*[consume_room(redis, AsyncSessionLocal, r) for r in ALLOWED_ROOMS])`，`redis = await aioredis.from_url(... decode_responses=True)`。
- 顶层 `if __name__ == "__main__": asyncio.run(main())`。

- [ ] **Step 5: 删除 `ws_recieve` 的同步落库**（保留 Stream 实时路径）：删除 W2 补丁插入的 `async with AsyncSessionLocal() ... db.commit()` 块及 `Message`/`AsyncSessionLocal` import（若之后未用）。
- [ ] **Step 6: compose 增加消费者服务**

```yaml
  chat-consumer:
    build: { context: ., args: { http_proxy: ${BUILD_PROXY:-}, https_proxy: ${BUILD_PROXY:-}, HTTP_PROXY: ${BUILD_PROXY:-}, HTTPS_PROXY: ${BUILD_PROXY:-} } }
    container_name: realtimehub-chat-consumer
    command: ["python", "-m", "app.chat.consumer"]
    restart: unless-stopped
    environment: [ "REDIS_HOST=redis", "REDIS_PORT=6379", "DATABASE_URL=mysql+aiomysql://app:apppass@mysql:3306/realtimehub" ]
    volumes: [ ".:/code" ]
    depends_on:
      redis: { condition: service_healthy }
      mysql: { condition: service_healthy }
```
（与 chat 服务同镜像构建配置；redis/mysql 健康后再起。）

- [ ] **Step 7: 绿灯 + 手动端到端**

```bash
.venv/bin/python -m pytest tests/test_consumer_persist.py -v   # 3 passed
.venv/bin/python -m pytest tests/ -q
docker compose up -d 2>&1 | tail -3
sleep 8
# 发一条消息（自包含内联脚本，不依赖 /tmp 文件）→ 等 2 秒 → 查 MySQL
docker exec -i realtimehub-chat python - <<'PY'
import asyncio, json, websockets
from app.core.security import create_access_token

async def main():
    token = create_access_token("11")   # alice（seed_demo 已建）
    async with websockets.connect(
        f"ws://127.0.0.1:9080/ws?username=alice&room=chat:1&token={token}"
    ) as ws:
        await ws.send(json.dumps({"msg": "async persist test"}))
        await asyncio.sleep(0.5)

asyncio.run(main())
PY
sleep 2
docker exec realtimehub-mysql mysql -uapp -papppass realtimehub -e "SELECT id, room_id, username, content, e_id FROM message ORDER BY id DESC LIMIT 3;" 2>/dev/null
docker logs --tail 3 realtimehub-chat-consumer
```
Expected: 新行 `e_id` 非空；消费者日志无异常。

- [ ] **Step 8: 全量 + 提交 + Day4 文档（Week4-Day4：为什么异步/至少一次/幂等设计）**

```bash
git add app/chat/models.py app/chat/consumer.py app/chat/ws/stream.py alembic/versions docker-compose.yml tests/test_consumer_persist.py docs/Week4-Day4-学习笔记.md
git commit -m "feat: async message persistence via redis consumer group

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 3: 可靠性验收——kill/重启不丢不重（Day5）

**Files:**
- Create: `docs/Week4-Day5-学习笔记.md`

- [ ] **Step 1: 停消费者 → 发消息 → 确认未落库**

```bash
docker stop realtimehub-chat-consumer
# 容器内连发 3 条消息（自包含内联脚本）
docker exec -i realtimehub-chat python - <<'PY'
import asyncio, json, websockets
from app.core.security import create_access_token

async def main():
    token = create_access_token("11")
    async with websockets.connect(
        f"ws://127.0.0.1:9080/ws?username=alice&room=chat:1&token={token}"
    ) as ws:
        for i in range(3):
            await ws.send(json.dumps({"msg": f"offline msg {i}"}))
        await asyncio.sleep(0.5)

asyncio.run(main())
PY
sleep 2
docker exec realtimehub-mysql mysql -uapp -papppass realtimehub -e "SELECT COUNT(*) FROM message WHERE created_at > NOW() - INTERVAL 2 MINUTE;" 2>/dev/null
docker exec realtimehub-redis redis-cli XPENDING chat:1:stream message_persist
```
Expected: 新消息未落库；XPENDING 有未确认消息。

- [ ] **Step 2: 重启消费者 → 消息被补上、无重复**

```bash
docker start realtimehub-chat-consumer
sleep 6
docker exec realtimehub-mysql mysql -uapp -papppass realtimehub -e "SELECT room_id, e_id, COUNT(*) c FROM message GROUP BY room_id, e_id HAVING c > 1;" 2>/dev/null
docker exec realtimehub-redis redis-cli XPENDING chat:1:stream message_persist
```
Expected: 无重复行（唯一索引生效）；XPENDING 清空或仅剩非 comment 事件（announcement 也会被 XACK——persist 返回 False 也要 ACK，确保队列清空）。

> 若 Step 2 发现 announcement 永留 Pending：在 consumer 中无论 persist 结果都执行 XACK（已按此实现），并把这一点写进文档。

- [ ] **Step 3: 写 `docs/Week4-Day5-学习笔记.md`**：kill 重启输出、At-least-once 图示、幂等唯一索引、XACK 时机、以及 W4 周总结 + 面试回答"为什么不直接在接口里写库"（阻塞、连接池、雪崩；Stream 削峰 + 消费者组 ACK/Pending 保不丢）。
- [ ] **Step 4: 全量测试 + 提交 + 推送**

```bash
.venv/bin/python -m pytest tests/ -q
git add docs/Week4-Day5-学习笔记.md
git commit -m "W4 Day 5: reliability verification notes

Co-Authored-By: Claude Code <noreply@anthropic.com>"
for i in 1 2 3 4; do out=$(timeout 60 git push 2>&1); rc=$?; echo "[推送 $i] rc=$rc | $(echo "$out" | tail -1)"; echo "$out" | grep -q "main -> main" && break; sleep 3; done
sync
```
