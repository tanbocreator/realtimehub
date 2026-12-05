# W4 Day 2 学习笔记：Set 关注与共同关注

> 记录于 2026-12-05。目标：用 Set 实现关注 / 取关 / 共同关注；`follow` 表与 `follow:{userId}` 集合双写；自关注拦截。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `follow_service.py` | ✅ `follow` / `unfollow` / `common_follows` |
| 路由 | ✅ `POST/DELETE /api/v1/follows/{id}`、`GET /api/v1/follows/{id}/common`（需登录） |
| 测试 | ✅ 3 个（关注+共同、自关注拦截、取关）；全量 **45 passed** |
| 实测 | ✅ 关注/重复关注 204、自关注 400、共同关注 [169]、取关后集合更新 |

**提交：** `feat: follow and common-follow with redis set`

## 二、核心概念：Set 为什么适合关注关系

Set = **无序、去重**集合。关注关系天然满足：
- 一个人关注一个人 → 只有"有/没有"，无重复 → Set 成员唯一性天然防重复关注
- 求"共同关注" = 两个 Set 的交集 → **`SINTER` 一条命令**

| 操作 | 命令 | 用途 |
|---|---|---|
| 关注 | `SADD follow:{uid} target` | 已存在返回 0（幂等） |
| 取关 | `SREM follow:{uid} target` | 返回 1 才算真的移除 |
| 共同关注 | `SINTER follow:{a} follow:{b}` | 集合交集 |
| 是否关注 | `SISMEMBER follow:{uid} target` | "我的关注"状态 |

与 ZSET 的区别：**关注不需要分数/排序**，只需要去重与集合运算 → Set 更省内存。

## 三、双写与一致性

- `follow` 表是**事实来源**（联合主键 `(user_id, follow_id)` 防重复）
- `follow:{userId}` 是**查询加速**（SINTER 交集）
- 一致性策略：DB 提交成功后再 `SADD`/`SREM`；唯一冲突视为幂等成功
- 自关注：`user_id == target_id` 直接 400（DB 不存自我关系）
- 共同关注结果**排除请求者本人**（防止把"自己"算进交集里）

## 四、验证记录

```
POST /follows/12    → 204
重复关注            → 204（幂等）
POST /follows/11    → 400（自关注）
GET  /follows/12/common → {"common":[169]}
DELETE /follows/12  → 204；SMEMBERS follow:11 = {169}
SINTER follow:11 follow:12 = {169}
pytest：45 passed（新增 3）
```

## 五、自测清单

- [ ] 为什么关注关系用 Set 而不是 ZSET？
- [ ] 重复关注为什么是幂等的？（SADD 返回值 + DB 联合主键）
- [ ] SINTER 是做什么的？共同关注为什么要排除本人？
- [ ] follow 表和 Redis Set 谁是事实来源？双写顺序为什么先 DB 后 Redis？
- [ ] SISMEMBER 可以做什么产品功能？

## 六、明日预告（Day 3 · 消费者组）

命令行练 `XGROUP CREATE / XREADGROUP / XACK / XPENDING`：两个窗口当两个消费者，一个读了不 ACK 就退出，看消息如何留在 Pending List。
