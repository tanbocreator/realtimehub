# W2 Day 2 学习笔记：JWT 与密码哈希

> 记录于 2026-12-04。目标：学 JWT 三段结构与密码哈希原理；写 `app/core/security.py`（bcrypt 哈希 + PyJWT 签发/校验），用测试证明性质。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `app/core/security.py` | ✅ `hash_password` / `verify_password` / `create_access_token` / `decode_access_token` |
| 测试 `tests/test_security.py` | ✅ 5 个：哈希回环、非法哈希、token 回环、过期拒绝、篡改拒绝 |
| 全量测试 | ✅ 12 passed（Day1 7 + 今天 5） |
| 实测演示 | ✅ bcrypt 前缀 `$2b$12$`；JWT 三段；sub=42 可解出 |

## 二、核心概念

### 1. JWT 三段结构

```
eyJhbGciOiJIUzI1NiJ9 . eyJzdWIiOiI0MiIsImV4cCI6Li4ufQ . 4pQ3k...签名
└──── header ────┘   └──────── payload ────────┘   └─ signature ─┘
```

- **header**：算法（HS256）
- **payload**：声明（`sub`=用户标识、`iat`=签发时间、`exp`=过期时间）
- **signature**：用密钥对前两段做 HMAC 签名——**payload 是明文可解码的，但改一个字节签名就对不上**，所以"不可伪造"≠"不可读"。**绝不要在 JWT 里放密码等敏感信息**。

### 2. 为什么密码要哈希而不是明文存

- 数据库泄露时明文密码直接裸奔；bcrypt 哈希**不可逆**
- bcrypt 每个哈希带**随机 salt**：同一个密码两次哈希结果不同（测试里断言了这点），彩虹表失效
- bcrypt 故意**慢**（cost=12）：暴力破解成本高

### 3. 测试怎么证明"过期拒绝"

```python
token = create_access_token("42", expires_minutes=-1)  # 签发一个已过期的
assert decode_access_token(token) is None               # 校验必须失败
```

篡改同理：`token + "x"` 签名校验失败 → None。

## 三、实测输出

```
bcrypt 哈希前缀: $2b$12$  | 校验: True False
JWT 三段: 3  | 解出 sub: 42
```

## 四、自测清单

- [ ] JWT 三段分别是什么？payload 能被人看到吗？能被人修改吗？
- [ ] 为什么同一密码两次 bcrypt 哈希结果不同？验证时怎么比对？
- [ ] `sub`、`exp` 各有什么用？
- [ ] 过期和篡改分别由哪一步拒绝？

## 五、明日预告（W2 Day 3 · 注册登录 + 第一个迁移）

- `app/db/`（async engine / session / Base）+ `app/auth/`（models/schemas/service/router）
- `alembic init` → 自动生成 → `upgrade head`（user 表第一个迁移）
- 验收：注册 → 登录拿 token → 解出 user_id；错密码 401
