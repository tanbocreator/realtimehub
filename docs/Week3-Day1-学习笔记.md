# W3 Day 1 学习笔记：WebSocket 握手鉴权（JWT + 房间成员）

> 记录于 2026-12-04。目标：WS 握手在 `accept` 之前校验 JWT 与房间成员资格；非成员/无效 token 直接拒绝（客户端 403）；两窗口带 token 正常聊天。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `app/chat/service.py` | ✅ `is_room_member(db, room_name, user_id)`（房间名→room.id→成员关系） |
| `scripts/seed_demo.py` | ✅ 幂等种子：建房间 chat:1/2/3、用户 alice/bob、拉进 chat:1，打印 token |
| `tests/conftest.py` | ✅ 新增 `session_factory` 夹具（服务层测试用 NullPool 会话） |
| `authenticate_ws` | ✅ token 解码 → user_id → 成员校验；失败返回 None |
| `/ws` 端点改造 | ✅ `accept` 之前调用鉴权；失败 `close()` → 客户端 403 |
| `templates/chat.html` | ✅ 新增 token 输入框（JS 自动拼进 WS URL） |
| 测试 | ✅ 新增 9 个（成员服务 4 + 握手鉴权 5），全量 **23 passed** |
| 实测 | ✅ 无 token 握手 HTTP 403；带 token 成员连接成功并收到消息 |

**提交：** `89bbea8`（成员服务+种子）→ `8fbd27b`（握手鉴权）→ `b1818be`（模板 token）

## 二、核心概念

### 1. 为什么鉴权要在 `accept` 之前？

`accept` 之后连接已建立，服务器还要读数据、跑协程；**在 accept 之前完成校验**，不合格的连接直接以握手失败（HTTP 403）结束——不浪费资源、不给未授权客户端建立会话的机会。

### 2. JWT 的 `sub` 就是 user_id

```python
payload = decode_access_token(token)   # 失败（过期/篡改/格式错）→ None
user_id = int(payload["sub"])          # 登录时写入 sub=str(user.id)
```

### 3. 房间成员校验为什么查库而不是查 Redis？

`room_member` 表是成员关系的**事实来源**（MySQL）；Redis 里的在线用户集合只表示"此刻谁连着"。鉴权问的是"这个人有没有资格"，所以查库。

### 4. 测试里的一个坑（依赖注入解决）

`authenticate_ws` 用应用全局 `AsyncSessionLocal`；而每个测试各自 `asyncio.run` 开新事件循环，**连接池里上一个循环的连接不能复用**（uvloop 直接报 `Transport closed`）。修法：测试里 `monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)` 注入 NullPool 工厂——生产代码零改动。

## 三、怎么操作

```bash
cd ~/realtimehub
.venv/bin/python -m scripts.seed_demo     # 打印 alice/bob 的 token（幂等，可重复跑）
```

浏览器（Windows）：开两个窗口 → `http://192.168.172.130:9080`
- 窗口 A：username=alice，token=alice 的 token，room=chat:1
- 窗口 B：username=bob，token=bob 的 token
- 第三个窗口 token 留空 → 连接被拒

## 四、验收记录

```
pytest：23 passed（18 + 5）
无 token 握手：HTTP 403（websockets InvalidStatusCode）
带 token 成员：连接成功，收到 "bob connected" 公告
页面 GET / → 200
```

**环境插曲：** 今天 git 对象库出现 7 个空对象（疑似磁盘满时段写入损坏），删除空对象后从 origin `fetch` 完整恢复，无数据丢失；随后 `git fsck` 干净。

## 五、自测清单

- [ ] 为什么握手鉴权要在 `accept` 之前？accept 之后再拒绝有什么区别？
- [ ] JWT 的 sub 存的是什么？decode 失败有哪几种原因？
- [ ] 成员校验为什么查 MySQL 不查 Redis？
- [ ] 测试里为什么要 monkeypatch `AsyncSessionLocal`？

## 六、明日预告（W3 Day 2 · 缓存基础）

Cache Aside：`GET /api/v1/shops/{id}` 先查缓存、miss 回源库并写缓存——然后用 4 条演进提交依次加上穿透/击穿/雪崩防护。


---

## 补记（W3 收尾 · 审查后安全修复，2026-12-05）

独立审查后补齐了三处安全/一致性问题（全部先红后绿）：

1. **Stream key 统一**：从 `{主机名}:{房间}:stream` 改为 **`{房间}:stream`**（如 `chat:1:stream`），在线用户集合同理 `{房间}:users`。
   - 好处：不同方式访问（IP/localhost）的用户进同一房间能看到彼此；管理员能读到用户消息。
2. **`/ws/moderator` 鉴权**：必须带 token 且账号昵称为 `moderator`，房间限定白名单（chat:1/2/3）。此前任何人可无鉴权读取任意 stream。
   - 角色表（role 列）留到 W4；当前用昵称做最小管理员标识。
3. **历史消息接口鉴权**：`GET /api/v1/chat/rooms/{room}/messages` 需要 `Authorization: Bearer <JWT>` 且为房间成员（401/403）。
   - 新增 `app/auth/deps.py` 的 `get_current_user` 依赖，后续所有需要登录的 REST 接口复用。

**实测**：管理员实时收到用户消息 ✓；Redis 中新 key 为 `chat:1:stream` ✓；历史接口无 token 401 / 非成员 403 / 成员 200 ✓；全量 **38 passed**。
