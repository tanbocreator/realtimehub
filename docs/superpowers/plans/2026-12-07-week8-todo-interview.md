# W8 缓冲 + 面试闭环实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用前两天收口 W1–W7 遗留的压测可复现性 / CI / 镜像问题，用后三天完成面试闭环（链路图、三条主线口述稿、4 条硬标准自测与简历），**不加任何业务新功能**。

**Architecture:** 不碰 `app/` 业务代码。Task 1–2 只改压测脚本、CI、`.dockerignore` 与 README；Task 3–5 只新增文档。所有任务以 pytest 95 passed、CI 绿、compose 冒烟为门。

**Tech Stack:** Python 3.11、pytest、httpx、locust、GitHub Actions、Docker Compose、Mermaid。

**Spec:** `docs/superpowers/specs/2026-12-04-realtimehub-architecture-design.md`；学习计划：8 周路线 W8（缓冲 + 面试闭环）。

## Global Constraints

- **不加新业务功能**：限流只写"改哪个文件、挂哪一层"，不实现。
- **测试基线 95 passed**；每个 Task 结束跑全量。
- 压测数字必须可复现；README 的数字与 `docs/Week7-Day1` 一致。
- 部署仍按用户决定跳过；4 条硬标准自测中 Live URL 一项如实标"跳过"。
- 代码/脚本中文注释；文档中文。每 Task 独立提交，`sync`，推送重试循环。

## Review Focus

- `loadtest_seckill.py` 不能把 409/401/500 算进成功 QPS；失败必须非 0 退出。
- `loadtest_setup.py` 的"预热缓存"必须真的通过 HTTP 打一次商铺接口；应用没起时要明确失败。
- CI 从空库跑 `alembic upgrade head` 后再 `alembic check`；失败摘要步骤在日志不存在时不能自己失败。
- `.dockerignore` 只能排除开发/密钥文件，不能排除运行时需要的 `app/`、`alembic/`、`templates/`、`scripts/`。
- 文档必须如实：口述稿是稿子不是录音；Live URL 跳过；自测结论要有证据。

---

### Task 1: 压测可复现性收口（Day1）

**Files:**
- Modify: `scripts/loadtest_setup.py`
- Modify: `scripts/loadtest_seckill.py`
- Modify: `scripts/seed_demo.py`、`scripts/seed_seckill.py`
- Modify: `README.md`（新增"压测复现"小节；修正缓存更新表述）
- Create: `docs/Week8-Day1-学习笔记.md`

**Interfaces:**
- `loadtest_setup.py` 继续输出 `/tmp/realtimehub_loadtest.json`（`shop_id` / `voucher_id` / `tokens`），新增：HTTP 预热 `GET /api/v1/shops/{shop_id}`、文件权限 0600、库存 key 设 TTL、`engine.dispose()` 放 finally。
- `loadtest_seckill.py` 输出字段不变（`total/ok/sold_out/already_bought/error/avg_ms/p95_ms/wall_s/qps`），但 `avg/p95/qps` 只统计 200 成功；`ok != total` 或 `error > 0` 时进程退出码 1（`--allow-partial` 可放行）。

- [ ] **Step 1: 先确认 RED（失败脚本仍退出 0）**

```bash
cd ~/realtimehub && .venv/bin/python scripts/loadtest_seckill.py --config /tmp/realtimehub_loadtest.json
echo "EXIT=$?"
```

用已耗尽的旧券跑；Expected：`ok=0`、`already_bought=300`，但 `EXIT=0`（证明问题存在）。

- [ ] **Step 2: 修改 `scripts/loadtest_seckill.py`**

成功时延数组只 append 200 的请求；失败计数保留；输出后：

```python
if not args.allow_partial and (counters["ok"] != total or counters["error"] > 0):
    raise SystemExit(1)
```

- [ ] **Step 3: 修改 `scripts/loadtest_setup.py`**

- 建库/建券/预热库存后，`httpx.AsyncClient` GET `${base_url}/api/v1/shops/{shop_id}`，非 200 抛错并提示先 `docker compose up -d`；
- 写 JSON 用临时文件 + `os.replace`，`os.chmod(path, 0o600)`；
- 给 `seckill:stock:{vid}` 设 TTL（活动结束 + 300s）；
- 主体包 `try/finally`，finally 里 `await engine.dispose()`。

- [ ] **Step 4: 种子脚本 dispose 移入 finally**

`seed_demo.py` / `seed_seckill.py`：把 `await engine.dispose()` 放进 `try/finally` 的 finally，异常路径也能释放。

- [ ] **Step 5: 验证 GREEN**

```bash
cd ~/realtimehub && PYTHONPATH=. .venv/bin/python scripts/loadtest_setup.py
ls -l /tmp/realtimehub_loadtest.json          # -rw------- 
docker exec realtimehub-redis redis-cli TTL seckill:stock:<vid>   # > 0
docker exec realtimehub-redis redis-cli EXISTS shop:cache:<shop_id>  # 1（已预热）
.venv/bin/python scripts/loadtest_seckill.py --config /tmp/realtimehub_loadtest.json; echo "EXIT=$?"
# Expected: ok=300, error=0, EXIT=0
.venv/bin/python scripts/loadtest_seckill.py --config /tmp/realtimehub_loadtest.json; echo "EXIT=$?"
# Expected: already_bought=300, EXIT=1（不再假装成功）
```

- [ ] **Step 6: README 增加"压测复现"小节并修正缓存表述**

写清：fresh setup → 预热已自动完成 → `REDIS_MAX_CONNECTIONS=200` → locust 30s → 秒杀脚本 → 用 MySQL/Redis 核对 300 单/库存 0；缓存一节改为"读路径已实现，更新删除缓存为后续项"。

- [ ] **Step 7: 全量测试 + Day1 笔记 + 提交**

```bash
.venv/bin/python -m pytest tests/ -q    # 95 passed
git add scripts/loadtest_setup.py scripts/loadtest_seckill.py scripts/seed_demo.py scripts/seed_seckill.py README.md docs/Week8-Day1-学习笔记.md
git commit -m "test: make load tests reproducible and fail on unexpected results"
sync
```

---

### Task 2: CI 与镜像收口（Day2）

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `.dockerignore`
- Modify: `README.md`（CI 触发说明、服务更新需 force-recreate）
- Create: `docs/Week8-Day2-学习笔记.md`

- [ ] **Step 1: CI 增加 `alembic check` 与失败摘要兜底**

迁移步骤后加 `alembic check`（本地已确认输出 `No new upgrade operations detected.`）；失败摘要步骤改为：

```yaml
run: |
  if [ -f /tmp/pytest.log ]; then
    { echo "## pytest failure (tail)"; echo '```'; tail -n 120 /tmp/pytest.log; echo '```'; } >> "$GITHUB_STEP_SUMMARY"
  else
    echo "no pytest log (earlier step failed)" >> "$GITHUB_STEP_SUMMARY"
  fi
```

`cache-dependency-path` 同时列 `requirements.txt` 与 `requirements-dev.txt`。

- [ ] **Step 2: `.dockerignore` 补齐开发/密钥文件**

追加：`tests/`、`day2_mini.py`、`day4_mini/`、`readme`、`requirements-dev.txt`、`docker-compose.yml`、`.github/`、`pytest.ini`、`.env.*`、`*.pem`、`*.key`。保留 `app/`、`alembic/`、`templates/`、`scripts/`。

- [ ] **Step 3: 重建镜像并核对内容**

```bash
docker compose build chat
docker run --rm realtimehub-chat:latest ls -a /code
# Expected: 无 tests/.env/.venv/.git/docker-compose.yml；有 app/alembic/templates/scripts
```

- [ ] **Step 4: 全量测试 + 推送 + CI 绿**

```bash
.venv/bin/python -m pytest tests/ -q    # 95 passed
git add .github/workflows/ci.yml .dockerignore README.md docs/Week8-Day2-学习笔记.md
git commit -m "ci: verify migration drift and harden docker context"
sync
for i in 1 2 3 4; do out=$(timeout 60 git push 2>&1); echo "[推送 $i] | $(echo "$out" | tail -1)"; echo "$out" | grep -q "main -> main" && break; sleep 3; done
# 用 GitHub API 确认最新 run conclusion=success
```

---

### Task 3: 完整链路图（Day3，只看文档不写代码）

**Files:**
- Create: `docs/Week8-Day3-完整链路图.md`

**Interfaces:** 无代码接口；内容必须与 `app/main.py`、路由、消费者实现一致。

- [ ] **Step 1: 画四条链路**（Mermaid + 文字步骤）

1. HTTP 历史消息：JWT → 成员校验 → MySQL 分页；
2. WebSocket 发消息：accept 前鉴权 → XADD → chat-consumer → MySQL；
3. 商铺详情：缓存命中 / 未命中 → 互斥锁 → MySQL → 回写；
4. 秒杀：时间窗 → Lua 闸门 + XADD → 200 queued → order-consumer → 四态 → MySQL。

每层写清：组件名、输入输出、解决什么问题、失败时的兜底。

- [ ] **Step 2: 不看代码自测**

合上代码，按图复述四条链路；卡壳点写进文档末尾"卡壳记录"（目标 ≤ 2 处）。

- [ ] **Step 3: 提交**

```bash
git add docs/Week8-Day3-完整链路图.md
git commit -m "docs: add end-to-end request flow diagrams"
sync
```

---

### Task 4: 三条主线口述稿 + 三个追问点（Day4）

**Files:**
- Create: `docs/Week8-Day4-三条主线口述稿.md`

- [ ] **Step 1: 三段 3 分钟口述稿**

每段结构：一句话结论 → 不这么做会怎样 → 机制 → 实测数字 → 可能追问。覆盖：
1. 缓存三兄弟（穿透/击穿/雪崩，对应代码文件）；
2. Lua 原子防超卖（闸门 + XADD 单脚本、乐观锁兜底、一人一单）；
3. Stream 削峰（消费者组/ACK/Pending/XAUTOCLAIM，vs List/Pub-Sub）。

- [ ] **Step 2: 过三个必背追问点**

按 `RealtimeHub-整体框架方案.md` 第九节写答案，并补充本项目实际文件位置。

- [ ] **Step 3: 硬标准 #3：给秒杀加限流改哪里**

写清：新增 `app/core/limiter.py`（Redis + Lua 滑动窗口/令牌桶），在 `app/seckill/router.py` 调用（路由层，先限流再进 service）；说明为什么不在 Lua 闸门里叠加（职责分离、可复用）。

- [ ] **Step 4: 提交**

```bash
git add docs/Week8-Day4-三条主线口述稿.md
git commit -m "docs: add interview scripts for the three core storylines"
sync
```

---

### Task 5: 4 条硬标准自测 + 简历定稿（Day5）

**Files:**
- Create: `docs/Week8-Day5-简历与自测.md`

- [ ] **Step 1: 逐条自测并留证据**

| # | 自测 | 证据 |
|---|---|---|
| 1 | 不看代码画链路 | 指向 Day3 文档；记录卡壳点 |
| 2 | 三条主线口述 | 指向 Day4 稿；自评是否脱稿 |
| 3 | 限流改哪里 | `app/core/limiter.py` + `app/seckill/router.py` |
| 4 | 一键运行 + 数字 | `docker compose up` 冒烟、README 数字、CI 绿；Live URL 标"按决定跳过" |

结论如实写：第 4 条为"部分完成（Live URL 跳过）"。

- [ ] **Step 2: 简历项目描述定稿**

按"项目名 + 一句话 + 3~4 条 bullet"写；数字只用实测（QPS 781 / P95 190ms；秒杀 300 单一致；95 tests）；**不写 Celery、不写未做的功能**。

- [ ] **Step 3: 最终验证**

```bash
cd ~/realtimehub && .venv/bin/python -m pytest tests/ -q    # 95 passed
docker compose config -q
docker compose ps                                           # 服务 Up，migrate Exited(0)
git status -sb                                              # main...origin/main
```

- [ ] **Step 4: 提交 + 推送 + CI 绿**

```bash
git add docs/Week8-Day5-简历与自测.md
git commit -m "docs: add final self-assessment and resume draft"
sync
for i in 1 2 3 4; do out=$(timeout 60 git push 2>&1); echo "[推送 $i] | $(echo "$out" | tail -1)"; echo "$out" | grep -q "main -> main" && break; sleep 3; done
```

---

## 自审记录

- **Spec 覆盖**：W8 的"补 TODO/欠测试（Task 1–2）、链路图（Task 3）、三条主线口述与追问（Task 4）、4 条硬标准与简历（Task 5）"全部有任务；"不加新功能"由 Global Constraints 约束。
- **步骤扫描**：Task 1–2 有可执行命令和 Expected；Task 3–5 是文档任务，验收为内容清单与最终测试，无 TBD。
- **接口一致**：Task 1 的脚本输出字段与 README 压测小节一致；Task 2 的 CI 步骤与 `requirements-dev.txt` 一致。
- **Review Focus 对应**：失败退出码（Task 1 Step 5）、预热（Step 3/5）、CI 空库检查（Task 2 Step 1）、镜像内容（Task 2 Step 3）、文档如实（Task 5 Step 1）。
- **比例**：W8 以文档与收口为主，计划未预写口述稿/简历正文。
