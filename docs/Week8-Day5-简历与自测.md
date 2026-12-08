# W8 Day 5：4 条硬标准自测 + 简历定稿

> 记录于 2026-12-07。原则：不用自我感觉，逐条对照证据；做不到的如实标注。

## 一、4 条硬标准自测

| # | 自测动作 | 证据 | 判定 |
|---|---|---|---|
| 1 | 不看代码，画出从请求进来到落库的完整链路 | `docs/Week8-Day3-完整链路图.md`（HTTP 历史、WS 消息、商铺缓存、秒杀四条） | ✅ 材料齐全；需本人合上代码复述一次，卡壳点见 Day3 第六节 |
| 2 | 口述三条主线：缓存三兄弟 / Lua 原子 / Stream 削峰 | `docs/Week8-Day4-三条主线口述稿.md`（含"不这么做会怎样"、文件位置、实测数字） | ✅ 稿子齐全；需本人各录一段 3 分钟复盘 |
| 3 | 现场改需求："给秒杀加个限流"，说出改哪个文件 | 新增 `app/core/limiter.py` + 在 `app/seckill/router.py` 调用；理由见 Day4 末节 | ✅ 可定位到文件与层次 |
| 4 | `docker compose up` 一键跑、有 Live URL、README 数字是实测的 | compose 5 服务 + migrate 自动建表；README QPS 781/P95 190ms；CI 绿 | ⚠️ **部分完成**：一键运行和实测数字完成；Live URL 按用户 2026-12-06 决定跳过 |

**结论**：第 1–3 条（最关键的"是不是你真做的"）材料与答案已就绪，待本人脱稿复述确认；第 4 条因 Live URL 跳过为部分完成。若之后补部署，按 `docs/Week7-Day5-学习笔记.md` 的清单执行即可补齐。

## 二、简历项目描述（定稿）

```text
RealtimeHub | 实时社交 / 秒杀后端（个人项目）        2026.11 - 2026.12
技术栈：Python · FastAPI · Redis · MySQL · SQLAlchemy 2.0 · Alembic ·
        WebSocket · Pydantic v2 · JWT · pytest · Docker · GitHub Actions

- 基于 FastAPI + Redis Streams 实现 WebSocket 聊天与消息异步落库：注册/登录后由
  后端签发 JWT，前端自动保存并连接（不在界面暴露 token）；握手前完成 JWT 与房间
  成员校验；消费者组用 ACK / Pending / XAUTOCLAIM 支持消费者故障恢复。
- 实现缓存三兄弟（空值缓存 / 互斥锁 / 随机 TTL）并接入安全分布式锁（Lua 校验
  持有者释放）；商铺详情热缓存 100 并发实测 QPS 781、P95 190ms。
- 用 Redis Lua 原子闸门 + 数据库乐观锁 + 唯一索引实现秒杀防超卖与一人一单；
  200 用户抢 50 库存验收：订单 50、库存 0、每用户 1 单。
- 用 Stream 消费者组做异步下单削峰：1000 请求、并发 50 下 service 层平均延迟
  从 284ms 降到 74ms；pytest 100 个测试，GitHub Actions CI，Docker Compose
  一键启动（含自动迁移）。
```

**明确不写**：
- ❌ Celery（8 周版没有使用）；
- ❌ 没实现的接口/功能（店铺更新、订单状态查询、云部署 Live URL）；
- ❌ 没有实测依据的数字。

## 三、面试前最后检查

```bash
cd ~/realtimehub
.venv/bin/python -m pytest tests/ -q     # 100 passed
docker compose config -q                 # 无输出
docker compose ps                        # 服务 Up；migrate Exited(0)
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:9080/    # 200
git status -sb                           # main...origin/main
```

- [ ] 三条主线各录 3 分钟，回听并记录卡壳点
- [ ] 合上代码画一次四条链路，卡壳 ≤ 2 处
- [ ] 能脱口说出：缓存三兄弟文件、Lua 脚本路径、消费者组名、订单四态
- [ ] 简历数字与 README 一致，能解释每个数字的测试条件
- [ ] 如果面试官问 Live URL：如实说明"按学习计划取舍暂未部署，可 Docker Compose 一键本地运行"，并说明部署方案

## 四、项目收尾清单

- [x] 三条主线代码 + 测试
- [x] README（架构图、技术取舍、实测数字、本地启动）
- [x] Docker Compose 一键启动 + 自动迁移
- [x] GitHub Actions CI（迁移 + 漂移检查 + pytest）
- [x] 压测脚本可复现、失败非 0 退出
- [x] W1–W8 学习笔记与实施计划入库
- [ ] Live URL（按决定跳过，需要时按 Day5 W7 清单补）
- [ ] 本人完成三次口述录音（W8 最后动作）

## 五、面试一句话总结

> 这是一个用 FastAPI + Redis + MySQL 做的实时社交/秒杀后端：聊天走 WebSocket + Stream 异步落库，商铺详情有缓存三兄弟，秒杀用 Lua 原子闸门 + Stream 削峰；实测 100 并发商铺 QPS 781/P95 190ms，秒杀 200 抢 50 无超卖，100 个测试 + GitHub Actions CI + Docker Compose 一键启动。
