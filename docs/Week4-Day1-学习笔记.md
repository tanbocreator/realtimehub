# W4 Day 1 学习笔记：ZSET 点赞与排行榜

> 记录于 2026-12-05。目标：Blog/Follow 模型与迁移；用 ZSET 实现点评点赞（幂等）与排行榜（ZREVRANGE）。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| Blog / Follow 模型 | ✅ 第四迁移 `2bbe50effd67`（空库链验证通过） |
| `like_service.py` | ✅ `like_blog` / `unlike_blog` / `blog_like_ranking` |
| 社交 REST 路由 | ✅ `/api/v1/blogs/{id}/like|unlike|likes`（写接口需登录） |
| 测试 | ✅ 新增 4 个（模型 1 + 点赞 3）；全量 **42 passed** |
| 实测 | ✅ 重复点赞计数不变；rankings 返回 user_id+时间戳 score；ZSET 键正确 |

**提交：** `ba5f66f`（模型+迁移）→ `feat: blog likes and ranking with zset`

## 二、核心概念：ZSET 为什么适合点赞/排行榜

ZSET = **有序集合**：每个成员（member）带一个分数（score），Redis 按分数自动排序。

- 本项目：`blog:liked:{blogId}`，member=`user_id`，score=`点赞时间戳(毫秒)`
- **成员即状态**：`ZSCORE` 能查到即表示"该用户已点赞"——天然的去重结构
- **排行榜**：`ZREVRANGE key 0 9 WITHSCORES` → 按分数（时间）从新到旧取前 10

| 操作 | 命令 | 用途 |
|---|---|---|
| 点赞 | `ZADD key NX score member` | NX：已存在不覆盖，返回 0 → 幂等 |
| 取消 | `ZREM key member` | 返回 1 才算"真的取消" |
| 排行 | `ZREVRANGE key 0 N-1 WITHSCORES` | 最近点赞在前 |
| 是否点过 | `ZSCORE key member` | 可做"我的点赞状态" |

## 三、幂等与计数一致性（面试常问）

- **ZADD NX 返回新增数**：0 表示已点过 → 不再加计数（防止重复点赞刷计数）
- **liked_count 是冗余字段**：事实来源是 ZSET，`liked_count` 只用于列表页展示；两者用"ZADD/ZREM 的返回值"驱动同步
- **不为负**：取消未点过的赞时 `ZREM` 返回 0，不改计数；SQL 层再用 `GREATEST(n-1, 0)` 兜底
- 生产中若丢了同步（如 Redis 重建），可用 `ZCARD key` 校准 `liked_count`

## 四、验证记录

```
like#1          → 200 {"liked_count": 1}
like#2（重复）   → 200 {"liked_count": 1}     ← 幂等
GET /likes      → {"ranking":[{"user_id":11,"score":1796442151089.1775}]}
ZREVRANGE blog:liked:10 0 -1 WITHSCORES → 11 / 1796442151089.1775
pytest：42 passed（新增 4）
```

## 五、自测清单

- [ ] ZSET 的 member 和 score 分别存什么？为什么 member 用 user_id？
- [ ] 重复点赞为什么不会把计数刷上去？（ZADD NX 的返回值）
- [ ] 取消没点过的赞，liked_count 会变成负数吗？哪两层防护？
- [ ] ZREVRANGE 和 ZRANGE 的区别？
- [ ] liked_count 和 ZSET 谁是"事实"？不一致时怎么校准？

## 六、明日预告（Day 2 · Set 关注）

`SADD/SREM/SINTER` 实现关注、取关、共同关注；`follow:{userId}` 集合与 `follow` 表双写；自关注拦截。
