# W7 Day 4 学习笔记：README——把项目讲给面试官听

> 记录于 2026-12-07。目标：README 按"一句话 → 截图 → 架构图 → 技术栈 → 技术取舍 → 实测数字 → 本地启动"组织，面试官两分钟内能判断这个项目值不值得问。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| README | ✅ 新建根目录 `README.md`，含 CI 徽章、截图、Mermaid 架构图、9 个接口表 |
| 技术取舍 | ✅ 缓存三兄弟 / Lua 防超卖 / Stream vs List-PubSub / 雪花 ID / 为什么不用 Celery |
| 实测数字 | ✅ W7 压测（QPS 781 / P95 190ms；秒杀 QPS 138 / P95 768ms）+ W6 同步 vs 异步对比 |
| 截图 | ✅ `docs/assets/chat.png`（WebSocket 聊天页，JWT + 房间） |
| 启动体验 | ✅ 种子脚本补 `engine.dispose()`，README 里的 `docker compose exec` 命令输出干净无报错 |
| 本地验证 | ✅ 全量 95 passed；`docker compose up` 的 migrate 服务已能从空库建 11 张表 |

**提交：** `docs: add project readme with measured benchmarks`

## 二、README 为什么这样排

1. **一句话 + 徽章**：先让读者知道"这是什么、CI 是不是绿的"。
2. **截图**：证明有可运行的界面；比纯文字更有说服力。
3. **架构图**：一张 Mermaid 图讲清 Web / 两个消费者 / Redis / MySQL 的关系。
4. **技术取舍**：这是后端面试的核心——不是"我用了什么"，而是"为什么这么选、不这么选会怎样"。
5. **实测数字**：数字必须带测试条件（并发数、时长、是否热缓存、service 层还是 HTTP），否则不可信。
6. **本地启动**：面试官想跑时能一条命令起来；`.env` 与迁移步骤不能省。
7. **部署说明**：如实写"暂未部署"，不放假链接——被追问时反而扣分。

## 三、技术取舍怎么写（示例）

| 问题 | 不这么做会怎样 | 这么做为什么解决 |
|---|---|---|
| 缓存穿透 | 不存在的 id 每次都查库 | 空值缓存 60s |
| 缓存击穿 | 热点 key 过期瞬间几百请求一起回源 | `SET NX EX` 互斥锁，只放一个请求回源；Lua 校验持有者释放 |
| 缓存雪崩 | 同一时刻大批 key 过期 | TTL 加随机 0~300s |
| 秒杀超卖 | 读-判-写非原子 | 单 Lua 脚本原子完成检查 + 扣减 + 标记 + 入队 |
| 削峰丢消息 | 同步写库扛不住峰值；List 弹出即删 | Stream 消费者组 + ACK + Pending + XAUTOCLAIM |
| 重复下单 | 网络重试/消费者重投 | 雪花主键幂等 + `(user_id, voucher_id)` 唯一索引 |

**写法原则**：每条只写"现象 + 机制"，不堆名词；数字全部来自实测。

## 四、启动命令验证

```text
docker compose up -d --build          → migrate 服务自动建表，chat/consumers 全部 Up
docker compose exec chat python -m scripts.seed_demo
  → alice / bob / moderator 三个 token，无 "Event loop is closed" 噪音
docker compose exec chat python -m scripts.seed_seckill
  → voucher_id=18 stock=97（Redis 库存已预热）
curl http://127.0.0.1:9080/           → 200
curl http://127.0.0.1:9080/docs       → Swagger
pytest tests/ -q                      → 95 passed
```

## 五、面试一句话

> README 从"一句话 + 架构图 + 技术取舍 + 实测数字"展开，每个取舍都按"不这么做会怎样 / 这么做为什么解决"写，压测数字带并发数、时长和热缓存前提。
