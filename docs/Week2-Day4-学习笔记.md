# W2 Day 4 学习笔记：聊天相关的表 + 历史分页 + 同步落库

> 记录于 2026-12-04。目标：建 Room / RoomMember / Message 三张表（第二个迁移）；历史消息分页接口；WS 收到消息时同步落库（先保证不丢，W4 再改异步）。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `app/chat/models.py` | ✅ Room / RoomMember / Message 三个 ORM 模型 |
| 第二个迁移 | ✅ `f5edfecdc839 create chat tables`；`alembic upgrade head` 成功 |
| `GET /api/v1/chat/rooms/{room}/messages` | ✅ 历史分页（MySQL 读，id 倒序 + `before_id` 游标） |
| WS 同步落库 | ✅ `ws_recieve` 里 xadd 之后插入 message 行（补丁脚本完成） |
| 实测 | ✅ 发消息 → MySQL 有记录；分页接口返回 JSON |

## 二、核心概念

### 1. 双写：Stream 是实时总线，MySQL 是事实存储

```
WS 收到消息
  ├── XADD 到 Redis Stream   → 实时分发给所有在线连接（低延迟）
  └── INSERT 到 MySQL        → 历史持久化（分页查询的数据源）
```

两者职责不同：Stream 负责"现在谁在线、实时到达"；MySQL 负责"翻历史"。历史分页接口**永远查 MySQL，不查 Stream**（Stream 有 MAXLEN 会裁剪）。

### 2. 游标分页 vs offset 分页

```python
# 接口支持 limit + before_id
where(Message.id < before_id)   # 游标：翻页稳定，新增消息不会导致重复/漏页
```
offset 分页在"边看边有新消息插入"的局面下会跳页/重复，游标分页（按 id 递减）是消息类数据的标准做法。

### 3. 两阶段演进的中间态

- `Message.room_id` 现在存的是**租户房间字符串**（如 `chat:1`），因为 WS 还是租户模式
- `Room` / `RoomMember` 表已建好但**尚未启用**——W3 引入 JWT 握手鉴权后，room_id 换外键、成员校验上线
- 这是架构 spec 里"两阶段演进"的具体落点：**表先就位，切换分周进行**

### 4. 同步落库的代价（W4 要修的点）

当前每个消息在 WS 协程里 `await db.commit()`——数据库慢会阻塞消息处理。W4 会改成：
消费一个独立进程读 Stream → 异步写 MySQL（消费者组 + ACK + Pending List 可靠性）。

## 三、验证记录

```
容器热重载：Application startup complete.
WS 发消息 → MySQL:
  id=1  chat:1  alice  hello from day3 test
历史接口 GET /api/v1/chat/rooms/chat:1/messages?limit=3 →
  [{"id":1,"room":"chat:1","username":"alice","msg":"hello from day3 test","created_at":"2026-12-04T03:14:42"}]
```

## 四、自测清单

- [ ] 为什么历史分页查 MySQL 而不是查 Stream？
- [ ] `before_id` 游标分页比 offset 好在哪？举个"边翻页边有新消息"的例子
- [ ] Message.room_id 为什么先存字符串？W3 会怎么改？
- [ ] 同步落库有什么风险？W4 的异步方案怎么解决？

## 五、明日预告（W2 Day 5 · 验收 + 测试）

- 发消息后 MySQL 查得到；**重启服务，历史还在**
- `tests/conftest.py`（测试 DB + AsyncClient 夹具）
- 2 个验收测试：注册成功、错密码 401
