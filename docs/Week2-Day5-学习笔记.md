# W2 Day 5 学习笔记：验收 + 测试（W2 收官）

> 记录于 2026-12-04。目标：验收"消息持久化"（重启后历史还在）；补齐测试夹具；写 2 个认证验收测试；全量测试全绿。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `tests/conftest.py` | ✅ 测试 DB（独立 engine + NullPool）、`AsyncClient` 夹具、`get_db` 依赖替换 |
| `tests/test_auth.py` | ✅ 2 个验收测试：注册成功（201/无密码字段）、错密码 401 |
| 全量测试 | ✅ **14 passed**（config 3 + redis 池 3 + security 5 + main 1 + auth 2） |
| 重启持久化验收 | ✅ 重启 chat 容器前后历史消息一致；WS 重启后正常 |

## 二、核心概念

### 1. 测试隔离：独立 engine + NullPool + 依赖替换

```python
test_engine = create_async_engine(settings.database_url, poolclass=NullPool)
# NullPool：每个连接都新建——因为测试里用 asyncio.run 各开各的事件循环，
# 连接池不能跨循环复用连接（否则报 "attached to a different loop"）。
app.dependency_overrides[get_db] = override_get_db  # 接口测试用测试会话
```

三个隔离点：**数据库会话**（依赖替换）、**连接池**（NullPool）、**数据**（随机手机号避免唯一冲突）。

### 2. pytest fixture 的两种作用域

- `scope="session"`：整个测试会话只跑一次（建表 `prepare_db`）
- 默认 function：每个测试一份（`client` 夹具，测试间互不影响）

### 3. 验收标准的写法

"重启服务，历史还在" 这条验收证明了：**消息真正的持久化在 MySQL，不依赖进程内存/Redis**。测试只检查接口行为，这条验收检查的是**架构属性**——两者互补。

## 三、W2 周总结（认证 + 持久化）

| 天 | 主题 | 核心产出 |
|---|---|---|
| Day 1 | 配置 | pydantic-settings + `.env` 模板；**Redis 连接池单例**（修复 W1 TODO） |
| Day 2 | JWT | bcrypt 密码哈希 + PyJWT 签发/校验（5 个测试） |
| Day 3 | 注册登录 | async SQLAlchemy + Alembic 第一个迁移（user 表）；注册/登录接口 |
| Day 4 | 聊天表 | Room/RoomMember/Message（第二个迁移）+ 历史分页 + 同步落库 |
| Day 5 | 验收 | conftest + 2 个验收测试；14 passed；重启持久化验证 |

**W2 结束后系统具备**：用户注册/登录、JWT、持久化聊天历史、14 个自动化测试。
**W1+W2 累计**：`app/` 按域分包（core / db / auth / chat），chat.py 已删除，容器热重载工作流稳定。

## 四、验收记录

```
重启前历史：[{"id":1,"room":"chat:1","username":"alice","msg":"hello from day3 test",...}]
docker compose restart chat → Application startup complete.
重启后历史：同上（一致 ✓）
重启后 WS：alice/bob 正常收发 ✓
pytest：14 passed
```

## 五、自测清单

- [ ] 测试为什么要用独立的 engine 和 NullPool？
- [ ] `dependency_overrides` 是干什么的？测试为什么不能直接用生产 DB 会话？
- [ ] "重启后历史还在"证明了什么架构属性？
- [ ] W2 修掉的 W1 TODO 是什么？（连接池每次新建的问题）

## 六、下周预告（W3 · 权限 + 测试 + 缓存三兄弟）

- Day 1：WS 握手**accept 之前**校验 JWT + 房间成员资格（不通过 403）；tests 累计 ≥5
- Day 2-5：商铺缓存三兄弟——穿透（空值缓存）、击穿（互斥锁）、雪崩（随机 TTL），每个都配验证与独立提交
