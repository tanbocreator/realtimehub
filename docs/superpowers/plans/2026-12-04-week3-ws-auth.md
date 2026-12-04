# W3 Day 1：WebSocket 握手鉴权 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** WS 握手在 `accept` 之前校验 JWT + 房间成员资格；非成员/无效 token 的握手被拒绝（客户端看到 403）；两个浏览器窗口带 token 仍能正常聊天。

**Architecture:** 新增 `app/chat/service.py`（`is_room_member` DB 查询）；在 `app/chat/ws/connection.py` 增加 `authenticate_ws`（解析 token → 查成员）；`endpoint.py` 在 accept 前调用它，失败即 `close()`；`templates/chat.html` 增加 token 输入框并随 WS URL 传递；`scripts/seed_demo.py` 生成演示房间/成员/token。

**Tech Stack:** FastAPI/Starlette（WS）、PyJWT（已有）、SQLAlchemy async（已有）、pytest + TestClient/httpx（已有）。

**Spec:** `docs/superpowers/specs/2026-12-04-realtimehub-architecture-design.md`（§5.2 JWT 链路、§6 W3 里程碑、§9 风险 4）

## Global Constraints

- 环境：`ssh realtimehub-vm`，项目根 `/home/tanbo/realtimehub`；Python 一律用 `.venv/bin/python`
- 虚拟机无直连外网：uv/pip/git 需代理 `http_proxy=http://192.168.172.1:10808 https_proxy=http://192.168.172.1:10808`，且 Windows 侧 v2rayN 必须运行
- 既有 14 个测试必须保持全绿；WS 路径 `/ws`、`/ws/moderator` 与页面路径不变
- `/ws/moderator` 本期不改（用户名=moderator 的规则保留，W4 再上管理员角色）
- 所有代码中文注释；每个 Task 独立 commit（信息英文 + 空行 + `Co-Authored-By: Claude Code <noreply@anthropic.com>`）
- 推送失败自动重试（`timeout 60 git push`，最多 4 次）

## Review Focus

- 模板未带 token → 两窗口聊天回归失败：Task 3 的验证必须真实打开两个带 token 的窗口，而非只测接口
- accept 之前 `close()` 的握手拒绝表现与 starlette 版本相关 → 拒绝逻辑用单元测试（`authenticate_ws` 返回 None）+ 运行中服务用 `websockets` 客户端断言 `InvalidStatus(403)`，不在 pytest 里断言具体关闭码
- 房间不存在（room 表无该 name）应拒绝 → Task 1 测试覆盖"房间名不存在"
- token 过期/被篡改 → 拒绝（复用 `decode_access_token` 返回 None）→ Task 2 测试覆盖
- 成员校验用独立 DB 会话（不依赖 FastAPI 请求上下文）→ `authenticate_ws` 内 `AsyncSessionLocal()` 自建会话，Task 2 测试验证

---

### Task 1: 房间成员校验服务 + 演示种子脚本

**Files:**
- Create: `app/chat/service.py`
- Create: `scripts/seed_demo.py`
- Modify: `tests/conftest.py`（新增 `session_factory` 夹具）
- Test: `tests/test_chat_service.py`

**Interfaces:**
- Consumes: `app.db.base.AsyncSessionLocal`、`app.chat.models.Room / RoomMember`、`app.auth.service.register_user`、`app.core.security.create_access_token`
- Produces: `async def is_room_member(db: AsyncSession, room_name: str, user_id: int) -> bool`；`scripts/seed_demo.py` 可 `python -m scripts.seed_demo` 运行，打印 alice/bob 的 token（供浏览器粘贴）

- [ ] **Step 1: 在 `tests/conftest.py` 末尾新增夹具**

```python
@pytest.fixture()
def session_factory():
    """给服务层测试用的会话工厂（NullPool，每测试自建会话）。"""
    return TestSession
```

- [ ] **Step 2: 写失败测试 `tests/test_chat_service.py`**

```python
# 服务层测试：is_room_member 对四种情况的判断
import asyncio

from app.auth.models import User
from app.chat.models import Room, RoomMember
from app.chat.service import is_room_member
from app.core.security import hash_password


def _setup(session_factory, phone, room_name):
    """建一个用户 + 一个房间 + 成员关系，返回 (user_id, room_id)。"""
    async def go():
        async with session_factory() as db:
            user = User(phone=phone, password_hash=hash_password("x"))
            room = Room(name=room_name)
            db.add_all([user, room])
            await db.commit()
            await db.refresh(user)
            await db.refresh(room)
            db.add(RoomMember(room_id=room.id, user_id=user.id))
            await db.commit()
            return user.id, room.id

    return asyncio.run(go())


def test_member_of_room_is_true(session_factory):
    user_id, _ = _setup(session_factory, "13000000001", "w3room:a")

    async def go():
        async with session_factory() as db:
            return await is_room_member(db, "w3room:a", user_id)

    assert asyncio.run(go()) is True


def test_non_member_is_false(session_factory):
    user_id, _ = _setup(session_factory, "13000000002", "w3room:b")

    async def go():
        async with session_factory() as db:
            # 房间存在，但传一个不存在的用户 id
            return await is_room_member(db, "w3room:b", user_id + 999999)

    assert asyncio.run(go()) is False


def test_unknown_room_is_false(session_factory):
    user_id, _ = _setup(session_factory, "13000000003", "w3room:c")

    async def go():
        async with session_factory() as db:
            return await is_room_member(db, "w3room:no-such-room", user_id)

    assert asyncio.run(go()) is False


def test_unknown_user_is_false(session_factory):
    _, _ = _setup(session_factory, "13000000004", "w3room:d")

    async def go():
        async with session_factory() as db:
            return await is_room_member(db, "w3room:d", 99999999)

    assert asyncio.run(go()) is False
```

- [ ] **Step 3: 运行测试，确认失败**

Run: `.venv/bin/python -m pytest tests/test_chat_service.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.chat.service'`

- [ ] **Step 4: 实现 `app/chat/service.py`**

```python
"""聊天域服务层：房间与成员查询（W3 Day1）。"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.models import Room, RoomMember


async def is_room_member(db: AsyncSession, room_name: str, user_id: int) -> bool:
    """判断 user_id 是否 room_name 的成员（房间不存在 → False）。"""
    # 房间按 name 查（WS 传的是 "chat:1" 这类房间名）
    room_id = await db.scalar(select(Room.id).where(Room.name == room_name))
    if room_id is None:
        return False
    # 成员关系唯一约束保证最多一条
    member_id = await db.scalar(
        select(RoomMember.id).where(
            RoomMember.room_id == room_id, RoomMember.user_id == user_id
        )
    )
    return member_id is not None
```

- [ ] **Step 5: 运行测试，确认通过**

Run: `.venv/bin/python -m pytest tests/test_chat_service.py -v`
Expected: PASS（4 passed）

- [ ] **Step 6: 实现 `scripts/seed_demo.py`**

```python
"""演示数据种子（W3）：建房间 chat:1/2/3、用户 alice/bob、拉进 chat:1，打印 token。

用法（仓库根目录）：.venv/bin/python -m scripts.seed_demo
"""
import asyncio

from sqlalchemy import select

from app.auth.models import User
from app.auth.service import register_user
from app.auth.schemas import UserRegister
from app.chat.models import Room, RoomMember
from app.core.security import create_access_token
from app.db.base import AsyncSessionLocal

ROOMS = ["chat:1", "chat:2", "chat:3"]
DEMO_USERS = [("alice", "13000001001", "secret123"), ("bob", "13000001002", "secret123")]


async def main():
    async with AsyncSessionLocal() as db:
        # 1) 房间（幂等）
        for name in ROOMS:
            exists = await db.scalar(select(Room.id).where(Room.name == name))
            if exists is None:
                db.add(Room(name=name))
        await db.commit()

        # 2) 用户（幂等）
        users = {}
        for nickname, phone, pwd in DEMO_USERS:
            user = await db.scalar(select(User).where(User.phone == phone))
            if user is None:
                user = await register_user(
                    db, UserRegister(phone=phone, password=pwd, nickname=nickname)
                )
            users[nickname] = user

        # 3) 成员关系：alice/bob 加入 chat:1（幂等）
        room_id = await db.scalar(select(Room.id).where(Room.name == "chat:1"))
        for user in users.values():
            member = await db.scalar(
                select(RoomMember.id).where(
                    RoomMember.room_id == room_id, RoomMember.user_id == user.id
                )
            )
            if member is None:
                db.add(RoomMember(room_id=room_id, user_id=user.id))
        await db.commit()

        # 4) 打印 token（粘到浏览器输入框）
        for nickname, user in users.items():
            print(f"{nickname} token: {create_access_token(str(user.id))}")


if __name__ == "__main__":
    asyncio.run(main())
```

同时创建 `scripts/__init__.py`（空文件 + 一行注释）使 `-m scripts.seed_demo` 可用。

- [ ] **Step 7: 运行种子脚本验证**

Run: `.venv/bin/python -m scripts.seed_demo`
Expected: 打印两行 `alice token: ...` / `bob token: ...`；重复运行不重复建数据

- [ ] **Step 8: 全量测试 + 提交**

```bash
.venv/bin/python -m pytest tests/ -q
git add app/chat/service.py scripts tests/conftest.py tests/test_chat_service.py
git commit -m "W3 Day 1: room membership service and demo seed script

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```
Expected: 18 passed（14 + 4）

---

### Task 2: 握手鉴权改造（token + 成员校验，accept 之前）

**Files:**
- Modify: `app/chat/ws/connection.py`（新增 `authenticate_ws`）
- Modify: `app/chat/ws/endpoint.py`（`/ws` 在 accept 前调用鉴权）
- Test: `tests/test_ws_auth.py`

**Interfaces:**
- Consumes: `app.chat.service.is_room_member`（Task 1）、`app.core.security.decode_access_token`、`app.db.base.AsyncSessionLocal`
- Produces: `async def authenticate_ws(websocket, chat_info: dict) -> int | None`（成功返回 user_id，失败返回 None）；端点在 accept 前调用，None → `await websocket.close(); return`

- [ ] **Step 1: 写失败测试 `tests/test_ws_auth.py`（单元 + 成员数据）**

```python
# authenticate_ws 的三种拒绝/通过场景（不依赖 starlette 的具体关闭表现）
import asyncio

from app.auth.models import User
from app.chat.models import Room, RoomMember
from app.chat.ws.connection import authenticate_ws
from app.core.security import create_access_token, hash_password


class FakeWS:
    """只需要 query_params 的假 websocket。"""
    def __init__(self, token=None):
        self.query_params = {} if token is None else {"token": token}


def _seed(session_factory, phone, room_name):
    async def go():
        async with session_factory() as db:
            user = User(phone=phone, password_hash=hash_password("x"))
            room = Room(name=room_name)
            db.add_all([user, room])
            await db.commit()
            await db.refresh(user); await db.refresh(room)
            db.add(RoomMember(room_id=room.id, user_id=user.id))
            await db.commit()
            return user.id
    return asyncio.run(go())


def test_authenticate_ws_rejects_missing_token(session_factory):
    assert asyncio.run(authenticate_ws(FakeWS(), {"username": "a", "room": "x"})) is None


def test_authenticate_ws_rejects_bad_token(session_factory):
    assert asyncio.run(authenticate_ws(FakeWS("not-a-token"), {"username": "a", "room": "x"})) is None


def test_authenticate_ws_rejects_non_member(session_factory):
    user_id = _seed(session_factory, "13000002001", "w3room:c")
    token = create_access_token(str(user_id))
    # 进一个没有成员关系的房间
    assert asyncio.run(authenticate_ws(FakeWS(token), {"username": "a", "room": "w3room:no"})) is None


def test_authenticate_ws_accepts_member(session_factory):
    user_id = _seed(session_factory, "13000002002", "w3room:d")
    token = create_access_token(str(user_id))
    got = asyncio.run(authenticate_ws(FakeWS(token), {"username": "a", "room": "w3room:d"}))
    assert got == user_id


def test_authenticate_ws_rejects_expired_token(session_factory):
    user_id = _seed(session_factory, "13000002003", "w3room:e")
    token = create_access_token(str(user_id), expires_minutes=-1)  # 已过期
    assert asyncio.run(authenticate_ws(FakeWS(token), {"username": "a", "room": "w3room:e"})) is None
```

注意：`authenticate_ws` 内部用 `AsyncSessionLocal`（应用 engine，连 .env 的 127.0.0.1:3307）——种子数据也要通过同一库（测试库=应用库的 realtimehub）。**测试数据用独立房间名**（w3room:xxx）避免与演示数据冲突。

- [ ] **Step 2: 运行测试，确认失败**

Run: `.venv/bin/python -m pytest tests/test_ws_auth.py -v`
Expected: FAIL — `ImportError: cannot import name 'authenticate_ws'`

- [ ] **Step 3: 在 `app/chat/ws/connection.py` 实现 `authenticate_ws`**

```python
from app.chat.service import is_room_member
from app.core.security import decode_access_token
from app.db.base import AsyncSessionLocal


async def authenticate_ws(websocket, chat_info: dict) -> int | None:
    """握手鉴权：token 有效且是房间成员才返回 user_id，否则 None。

    独立自建 DB 会话（不依赖请求级依赖），供 accept 之前调用。
    """
    token = websocket.query_params.get("token")
    payload = decode_access_token(token) if token else None
    if payload is None:
        return None
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        return None
    async with AsyncSessionLocal() as db:
        if not await is_room_member(db, chat_info["room"], user_id):
            return None
    return user_id
```
（保持文件顶部原有 import 风格；新增 import 按字母序插入。）

- [ ] **Step 4: 运行测试，确认通过**

Run: `.venv/bin/python -m pytest tests/test_ws_auth.py -v`
Expected: PASS（5 passed）

- [ ] **Step 5: 修改 `app/chat/ws/endpoint.py` 的 `/ws` 处理函数**

在 `cvar_chat_info.set(chat_info)` 之后、`verify_user_for_room` 之前插入：

```python
    # W3 Day1：握手鉴权（token 有效 + 房间成员），不通过直接拒绝（客户端 403）
    user_id = await authenticate_ws(websocket, chat_info)
    if user_id is None:
        await websocket.close()   # accept 之前关闭 → 握手被拒
        return
```

并补 `from app.chat.ws.connection import authenticate_ws`（并入现有 connection 导入行）。
**保留**原有 `verify_user_for_room`（用户名重复/房间白名单校验），行为不变。

- [ ] **Step 6: 验证运行中的服务拒绝无 token 连接**

```bash
sleep 5   # 等容器热重载
docker logs --tail 3 realtimehub-chat
.venv/bin/python - <<'PY'
import asyncio, websockets
async def main():
    try:
        async with websockets.connect("ws://127.0.0.1:9080/ws?username=x&room=chat:1"):
            print("不应成功（无 token）")
    except websockets.exceptions.InvalidStatus as e:
        print("握手被拒 HTTP", e.response.status_code)
asyncio.run(main())
PY
```
Expected: `握手被拒 HTTP 403`；容器日志出现 `Application startup complete.`

- [ ] **Step 7: 全量测试 + 提交**

```bash
.venv/bin/python -m pytest tests/ -q
git add app/chat/ws/connection.py app/chat/ws/endpoint.py tests/test_ws_auth.py
git commit -m "W3 Day 1: authenticate websocket handshake with JWT and room membership

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```
Expected: 23 passed（18 + 5）

---

### Task 3: 模板 token 输入 + 手动双窗口验收

**Files:**
- Modify: `templates/chat.html`（表单加 token 输入框）

**Interfaces:**
- Consumes: 无（纯前端）
- Produces: 浏览器聊天页带 `token` 输入框；WS URL 自动带 `&token=...`

- [ ] **Step 1: 修改 `templates/chat.html` 的表单**

在 username 输入框所在表单（`id="chat-info"`）内追加：

```html
            token: <input type="text" name="token" value="" autocomplete="off"
                         placeholder="粘贴 seed_demo 打印的 token"/>
```

（前端 JS 已把整个表单序列化为 URL 参数，无需改 JS；无 token 时仍会带 `token=` 空值 → 后端拒绝。）

- [ ] **Step 2: 手动验收（两个窗口）**

1. `.venv/bin/python -m scripts.seed_demo` 打印 alice/bob token
2. Windows 浏览器开两个窗口 `http://192.168.172.130:9080`
3. 窗口 A：username=alice，token=alice 的 token，room=chat:1 → 应成功并看到公告
4. 窗口 B：username=bob，token=bob 的 token → 互发消息
5. 再开一个窗口：token 留空 → 连接应被拒（页面报断开）

- [ ] **Step 3: 提交**

```bash
git add templates/chat.html
git commit -m "W3 Day 1: add token input to chat page

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: 阶段文档 + 推送

**Files:**
- Create: `docs/Week3-Day1-学习笔记.md`

- [ ] **Step 1: 写文档（必含小节）**

1. 今天完成了什么（成员服务/种子脚本/握手鉴权/模板 token/测试数）
2. 核心概念：WS 握手中鉴权为何在 accept 之前；JWT sub→user_id；成员校验为何查库
3. 操作：seed 脚本用法、浏览器带 token 步骤、无 token 403 验证
4. 验收记录（403 实测、双窗口聊天、pytest 计数）
5. 自测清单（3-5 问）
6. 明日预告（缓存三兄弟）

- [ ] **Step 2: 提交 + 推送（重试）**

```bash
git add docs/Week3-Day1-学习笔记.md
git commit -m "W3 Day 1: add stage summary notes

Co-Authored-By: Claude Code <noreply@anthropic.com>"
for i in 1 2 3 4; do
  out=$(timeout 60 git push 2>&1); rc=$?
  echo "[推送 $i] rc=$rc | $(echo "$out" | tail -1)"
  echo "$out" | grep -q "main -> main" && break
  sleep 3
done
```
