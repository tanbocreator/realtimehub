# W8 Day 1 学习笔记：压测可复现性收口

> 记录于 2026-12-07。目标：让 README 里的压测数字真的能被别人按步骤复现，并让脚本在"其实失败了"时不再假装成功。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| 秒杀压测口径 | ✅ avg/P95/QPS 只统计 HTTP 200；失败默认退出码 1（`--allow-partial` 可放行） |
| 压测数据准备 | ✅ setup 真正 HTTP 预热商铺缓存；配置原子写 + 权限 0600；库存 key 设 TTL |
| 连接清理 | ✅ `loadtest_setup` / 两个 seed 脚本的 `engine.dispose()` 移入 `finally` |
| README | ✅ 新增"压测复现"小节；修正"更新时删缓存"的过度表述；补 consumer 重建说明 |
| 验证 | ✅ 第二轮全失败时 `EXIT=1`；setup 输出 `cache_warmed=true`、文件 `-rw-------`、TTL 7499s；95 passed |

**提交：** `test: make load tests reproducible and fail on unexpected results`

## 二、RED：原来的脚本会"谎报成功"

用已经售罄的券再跑一次：

```text
{"total": 300, "ok": 0, "sold_out": 300, "error": 0,
 "avg_ms": 360.52, "p95_ms": 729.74, "qps": 132.4}
EXIT=0
```

问题有两个：

1. **退出码 0**：300 个请求全部失败（410 售罄），脚本仍然"成功退出"，CI/人都会被骗；
2. **指标掺水**：`avg/P95/QPS` 把失败请求也算进去，失败得越快，QPS 反而越高。

## 三、GREEN：修复后的行为

### 1. 秒杀脚本

```text
第一轮（券有库存）：
{"total": 300, "ok": 300, "sold_out": 0, "error": 0,
 "avg_ms": 395.81, "p95_ms": 684.77, "wall_s": 2.51, "qps": 119.3}
EXIT=0

第二轮（券已售罄）：
{"total": 300, "ok": 0, "sold_out": 300, "error": 0,
 "avg_ms": null, "p95_ms": null, "wall_s": 2.47, "qps": 0.0}
EXIT=1
```

- 只把 200 的耗时放进 `ok_latencies`；
- `ok != total` 或 `error > 0` → 非 0 退出；
- 想容忍部分失败时显式加 `--allow-partial`。

### 2. setup 预热与文件安全

```text
{"shop_id": 4, "voucher_id": 427, "tokens": 300, "cache_warmed": true}
-rw------- 1 tanbo tanbo 45345 ... /tmp/realtimehub_loadtest.json
TTL seckill:stock:427 = 7499
EXISTS shop:cache:4 = 1
```

- setup 最后用 `httpx` 真正 GET 一次 `/api/v1/shops/{id}`，失败就提示先 `docker compose up -d`——保证测的是**热缓存**路径；
- 300 个 JWT 写在 `/tmp`，权限收紧到 0600；
- 库存 key 加了"活动结束 + 300s"的 TTL，不再永久残留；
- 配置文件用临时文件 + `os.replace` 原子写入，避免半截文件被读。

### 3. 异常路径也清理

`seed_demo.py`、`seed_seckill.py`、`loadtest_setup.py` 都改成 `try/finally`，无论成功失败都 `engine.dispose()`；复测 stderr 中 `Event loop is closed` 计数为 0。

## 四、README 的"压测复现"小节

新增了 4 步命令：启动服务 → setup（自动预热）→ locust 商铺 → 秒杀脚本；并写明"重复跑秒杀前要重新 setup"和一致性核对方法。这样面试官问"数字怎么测的"时，可以直接把命令跑一遍。

## 五、面试一句话

> 压测脚本只统计成功请求的延迟，失败时以非 0 退出；setup 会真正预热缓存、给临时 token 文件 0600 权限、给库存 key 设 TTL——保证 README 的数字可复现，而不是一次性截图。
