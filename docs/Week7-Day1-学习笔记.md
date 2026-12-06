# W7 Day 1 学习笔记：压测——商铺详情与秒杀的实测数字

> 记录于 2026-12-06。目标：用 locust/HTTP 脚本测出可写进简历的真实 QPS 与 P95，并保证数字有可复现的测试条件。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| 压测数据准备 | ✅ `scripts/loadtest_setup.py`：独立商铺 + 300 用户 + stock=300 的券 + Redis 预热，产出 `/tmp/realtimehub_loadtest.json` |
| 商铺详情压测 | ✅ locust，100 并发 × 30s：**23,328 请求、0 失败、QPS 781、P95 190ms** |
| 秒杀接口压测 | ✅ 300 个独立用户各一单、并发 50：**300/300 成功、avg 342.07ms、P95 767.57ms、QPS 137.9** |
| 一致性核对 | ✅ DB 订单 300、用户 300、库存 0、Redis 库存 0、XPENDING 0 |
| 容量问题修复 | ✅ 首轮 100 并发出现 1186 个 500（Redis 池默认 50），把 chat 的 `REDIS_MAX_CONNECTIONS` 调到 200 后 0 失败 |

**提交：** `test: add reproducible load tests for shop and seckill`

## 二、测试环境与方法

- Ubuntu 24.04 VM；FastAPI 跑在 Docker（**单 uvicorn worker**，`--reload` 开发模式）；MySQL 8 / Redis 7 同机 Docker。
- 压测客户端：宿主机 `.venv`，请求打到 `http://127.0.0.1:9080`（宿主机端口映射）。
- 商铺：locust，100 并发用户无等待持续 GET，30 秒；**测试前先 GET 一次预热缓存**，测的是热缓存路径（Cache Aside 命中）。
- 秒杀：`scripts/loadtest_seckill.py`（httpx async，信号量 50），300 个 token 对应 300 个不同用户，每人只下一次单；返回 200 即"已入队"，后台 order-consumer 异步落库。

## 三、实测数字

### 商铺详情（热缓存）

| 指标 | 数值 |
|---|---|
| 并发用户 | 100（无等待） |
| 时长 | 30 s |
| 总请求 | 23,328 |
| 失败 | 0（0.00%） |
| QPS | **781.0** |
| 中位数 | 110 ms |
| P95 | **190 ms** |
| P99 | 230 ms |
| 最大 | 732 ms |

### 秒杀接口（HTTP，一人一单）

| 指标 | 数值 |
|---|---|
| 用户数 / 请求数 | 300 |
| 并发（信号量） | 50 |
| 成功 queued | 300（0 失败、0 售罄、0 重复） |
| avg | **342.07 ms** |
| P95 | **767.57 ms** |
| 总耗时 | 2.18 s |
| QPS | **137.9** |

**一致性**：MySQL `order` 300 行、去重用户 300、voucher.stock=0；Redis `seckill:stock:265`=0；`XPENDING stream.orders order_persist`=0。

## 四、压测中发现的问题：Redis 连接池上限

第一轮商铺压测（100 并发）结果：

```text
21,012 请求 / QPS ~700 / P95 240ms
1186 × HTTP 500，269 × RemoteDisconnected
服务端日志：redis.exceptions.ConnectionError: Too many connections
```

根因：`init_redis_pool()` 的连接池上限是 50（W6 审查 M-4 已指出"池满立即抛错、不等待"），100 个并发请求同时要 Redis 连接，超过上限的请求直接 500。

**修复**：compose 给 chat 服务加 `REDIS_MAX_CONNECTIONS=200`，重建容器后复测——同样的 100 并发变成 23,328 请求、0 失败、QPS 781、P95 190ms。这个数字才是有效容量。

**教训**：压测的价值就在于把"并发超过池上限"这种平时看不见的问题打出来；如果只测 50 并发，刚好卡在池子容量上，数字会好看但不可信。

## 五、和 W6 service 层基准的区别

| 口径 | W6 `bench_seckill.py` | 今天 `loadtest_seckill.py` |
|---|---|---|
| 调用方式 | 直接调 `seckill_async()` | HTTP → 路由 → 鉴权 → service |
| 包含 | 业务逻辑 | + HTTP 解析、JWT 校验、依赖注入 |
| 用途 | 同步 vs 异步的**相对**对比 | 简历上的**接口** QPS/P95 |

所以 W6 的 74ms（异步 service）与今天的 342ms（HTTP avg）不矛盾：口径不同，且今天 300 个请求里有 MySQL 读券 + 300 个 JWT 校验 + 单 worker。

## 六、面试一句话

> 在单 worker 的 VM 环境实测：商铺详情走 Redis 热缓存，100 并发下 QPS 781、P95 190ms、0 失败；秒杀接口 300 个独立用户各下一单，QPS 约 138、P95 768ms，订单数与库存完全一致。压测还暴露并修复了 Redis 连接池上限导致的 500。
