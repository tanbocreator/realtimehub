# W2 Day 3 学习笔记：注册登录 + 第一个数据库迁移

> 记录于 2026-12-04。目标：搭好 async SQLAlchemy 基础设施，实现注册/登录接口，用 Alembic 完成 user 表的第一个迁移。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `app/db/base.py` | ✅ async engine / Session 工厂 / ORM Base |
| `app/db/deps.py` | ✅ `get_db` 依赖（按请求给会话） |
| `app/auth/` 域 | ✅ models（user 表）/ schemas / service / router（注册、登录） |
| `app/main.py` | ✅ 挂载 auth 路由（prefix `/api/v1/auth`） |
| Alembic | ✅ `alembic init` → 第一个迁移 `d45b3aec0cea`（user 表）→ `upgrade head` |
| compose | ✅ chat 注入 `DATABASE_URL`（容器内 `mysql:3306`）+ `depends_on: mysql healthy` |
| 依赖坑 | ✅ MySQL 8 默认 `caching_sha2_password` 需要 `cryptography` 包（venv + 镜像都已补） |

## 二、核心概念

### 1. 双驱动：运行用 aiomysql，迁移用 pymysql

```python
# 应用运行（异步）：mysql+aiomysql://app:apppass@mysql:3306/realtimehub
# Alembic 迁移（同步）：mysql+pymysql://...   ← env.py 里把 +aiomysql 替换掉
```
Alembic 不支持 async 驱动，所以迁移单独用同步驱动；连接串从同一份配置派生，不重复写。

### 2. Alembic 工作流（三连）

```
alembic init alembic               # 首次：生成目录结构
alembic revision --autogenerate    # 对比模型(metadata) vs 数据库 → 生成迁移脚本
alembic upgrade head               # 执行迁移；alembic_version 表记录当前版本
```
自动生成的迁移**要看一眼再执行**（本次生成了 user 表 + ix_user_phone 索引）。

### 3. 注册/登录的完整链路

```
POST /api/v1/auth/register
  → router 校验入参（pydantic）
  → service：查重（409）→ hash_password(bcrypt) → INSERT
  → 返回 UserOut（绝不包含 password_hash）

POST /api/v1/auth/login
  → service：查用户 → verify_password
  → 失败统一 401（不暴露"用户不存在"还是"密码错"）
  → 成功 create_access_token(str(user.id)) → sub = user_id
```

### 4. 状态码约定（面试常问）

| 场景 | 状态码 |
|---|---|
| 注册成功 | 201 |
| 登录失败 / 错密码 | 401 |
| 手机号已注册 | 409 |

## 三、验收记录（全部实测）

```
注册         → HTTP 201  {"id":2,"phone":"13900001111","nickname":"w2tester"}
登录         → HTTP 200  {"access_token":"eyJ...","token_type":"bearer"}
解 token     → sub(user_id) = 2
错密码       → HTTP 401
重复注册     → HTTP 409
```

## 四、自测清单

- [ ] 为什么运行和迁移用两个驱动？连接串怎么做到只维护一份？
- [ ] `alembic_version` 表是干什么的？`upgrade head` 做了什么？
- [ ] 注册接口为什么不能返回 password_hash？pydantic 的 `response_model` 起了什么作用？
- [ ] 登录失败为什么统一 401 而不是分开提示"用户不存在/密码错"？
- [ ] `caching_sha2_password` 需要 cryptography，这个坑怎么发现的？

## 五、明日预告（W2 Day 4 · 聊天相关的表）

- `app/chat/models.py`：Room / RoomMember / Message（第二个迁移）
- `GET /api/v1/chat/rooms/{room}/messages` 历史分页（MySQL，游标 before_id）
- WS 收到消息时**同步落库**（先保证不丢；W4 改异步消费者）
