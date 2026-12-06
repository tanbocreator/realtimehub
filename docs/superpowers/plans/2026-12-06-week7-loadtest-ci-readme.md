# W7 压测 + 打包 + CI + README 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给 RealtimeHub 补上可复现的压测数字、可一带而过的 Docker 打包、GitHub Actions CI 绿勾，以及一份能直接放简历的 README。

**Architecture:** 压测分两条线：商铺详情是持续 GET（locust 测热缓存 QPS/P95），秒杀是"每个用户一单"的一次性请求（专用 async 脚本测吞吐与延迟）。打包只做工程化收口（.dockerignore、去掉镜像里的 --reload、验证 compose 重建）。CI 用 GitHub Actions 服务容器跑 MySQL/Redis，执行 Alembic 迁移与全量 pytest。README 汇总架构、技术取舍与实测数字。**部署按用户 2026-12-06 决定跳过，不在本计划范围。**

**Tech Stack:** Python 3.11、FastAPI、Redis 7、MySQL 8、SQLAlchemy 2.0、pytest、locust、Docker Compose、GitHub Actions。

**Spec:** `docs/superpowers/specs/2026-12-04-realtimehub-architecture-design.md`（架构 spec）；学习计划：`边学边干-学习路线(8周).md` 的 W7。

## Global Constraints

- **部署明确不做**：README 不写 Live URL、不写假链接；写"本地一键启动"并说明部署为可选项。
- **不新增业务功能**；只允许压测脚本、打包配置、CI、文档。
- 代码与脚本必须带中文注释；文档用中文。
- 新 Python 依赖统一用 `~/.local/bin/uv pip install --python .venv/bin/python <pkg> --index-url https://pypi.tuna.tsinghua.edu.cn/simple` 安装，并把解析出的版本写进 `requirements-dev.txt`。
- `.env`、token、压测生成物不入库；`/tmp/realtimehub_loadtest.json` 含 JWT，测试结束可删除。
- 每个 Task 独立提交；写入后 `sync`；推送用 4 次重试循环（SSH 经代理偶发超时）。
- 测试基线 **95 passed**，任何任务结束时全量测试必须仍为 95 passed（新增测试除外）。
- 运行环境：`ssh realtimehub-vm`，仓库 `~/realtimehub`；HTTP 服务 `http://127.0.0.1:9080`；MySQL 宿主机 `127.0.0.1:3307`；Redis `127.0.0.1:6379`。

## Review Focus

- 压测脚本只创建自己的商铺/用户/券，不删除、不清空任何已有业务数据。
- 商铺详情是"热缓存"QPS：测试前必须先 GET 一次预热，README 数字注明该前提。
- 秒杀压测的 300 个 token 必须对应 300 个不同用户；结束后 DB 订单数 = 300、库存 0、无重复用户。
- CI 从空库开始：必须先跑 `alembic upgrade head`，不能依赖本地已有表。
- Docker 镜像不得包含 `.venv`、`.git`、`.env`；镜像 CMD 不得带 `--reload`（开发热重载应只出现在 compose 的 command 里）。

---

### Task 1: 压测基础设施与实测数字（Day1）

**Files:**
- Create: `scripts/loadtest_setup.py`
- Create: `scripts/locustfile.py`
- Create: `scripts/loadtest_seckill.py`
- Create: `requirements-dev.txt`
- Create: `docs/Week7-Day1-学习笔记.md`

**Interfaces:**
- `loadtest_setup.py` 输出 JSON 到 `/tmp/realtimehub_loadtest.json`：`{"shop_id": int, "voucher_id": int, "tokens": list[str]}`；同时创建 300 个用户、1 张 stock=300 的券并预热 Redis。
- `locustfile.py` 读取环境变量 `LOADTEST_CONFIG`（默认 `/tmp/realtimehub_loadtest.json`），只定义 `ShopUser`。
- `loadtest_seckill.py` 读取同一 JSON，输出一行 JSON：`{"total", "ok", "sold_out", "error", "avg_ms", "p95_ms", "wall_s", "qps"}`。

- [ ] **Step 1: 写 `scripts/loadtest_setup.py`**

要点：用 `AsyncSessionLocal` 建 `Shop(name="压测商铺-<hex>")`、300 个 `User`（复用同一个 `hash_password("x")`）、1 个 `Voucher(stock=300)` + `SeckillVoucher`（UTC 活动窗口）；用 `create_access_token(str(uid))` 生成 300 个 token；`redis.set("seckill:stock:<vid>", 300)`、`redis.delete("seckill:order:<vid>")`；`json.dump` 写 `/tmp/realtimehub_loadtest.json`；结束 `await engine.dispose()`。全部中文注释。

- [ ] **Step 2: 运行 setup 脚本并核对状态**

```bash
cd ~/realtimehub && PYTHONPATH=. .venv/bin/python scripts/loadtest_setup.py
```

Expected：打印 `shop_id` / `voucher_id` / `tokens=300`；`redis-cli GET seckill:stock:<vid>` 返回 `300`；MySQL `SELECT COUNT(*) FROM user` 比之前多 300。

- [ ] **Step 3: 预热商铺缓存**

```bash
curl -s "http://127.0.0.1:9080/api/v1/shops/<shop_id>" | head -c 200
```

Expected：200 JSON；`redis-cli KEYS "shop:cache:*"` 能看到对应 key（确认打的是热缓存）。

- [ ] **Step 4: 写 `scripts/locustfile.py`（只测商铺详情）**

`ShopUser(HttpUser)`：`wait_time = constant(0)`；`@task` 里 `self.client.get(f"/api/v1/shops/{CONFIG['shop_id']}", name="/api/v1/shops/{id}")`。

- [ ] **Step 5: 安装 locust 并生成 `requirements-dev.txt`**

```bash
cd ~/realtimehub && /home/tanbo/.local/bin/uv pip install --python .venv/bin/python locust --index-url https://pypi.tuna.tsinghua.edu.cn/simple
.venv/bin/locust --version    # 记录版本
```

`requirements-dev.txt` 内容：`-r requirements.txt`、`pytest==<当前 venv 中版本>`、`locust==<刚安装的版本>`。

- [ ] **Step 6: 跑商铺压测（100 并发 × 30s）**

```bash
cd ~/realtimehub && .venv/bin/locust -f scripts/locustfile.py ShopUser \
  --headless -u 100 -r 100 -t 30s --host http://127.0.0.1:9080 \
  --csv /tmp/locust_shop --only-summary
```

Expected：输出 `Aggregated` 行；记录 **请求数、QPS、P95（毫秒）**。

- [ ] **Step 7: 写 `scripts/loadtest_seckill.py` 并跑秒杀压测**

要点：`httpx.AsyncClient(limits=Limits(max_connections=100))`；`asyncio.Semaphore(50)`；对每个 token POST `/api/v1/vouchers/seckill/<vid>`，记录耗时；统计 200 / 410 / 409 / 其他；`p95 = sorted(latencies)[int(0.95*(n-1))]`；QPS = total / wall。

```bash
cd ~/realtimehub && .venv/bin/python scripts/loadtest_seckill.py \
  --config /tmp/realtimehub_loadtest.json --base-url http://127.0.0.1:9080
```

Expected：`ok=300, sold_out=0, error=0`；墙钟时间内完成。

- [ ] **Step 8: 核对秒杀一致性**

```bash
docker exec realtimehub-mysql mysql -uapp -papppass realtimehub -N -e \
  "SELECT COUNT(*), COUNT(DISTINCT user_id) FROM \`order\` WHERE voucher_id=<vid>;" 2>/dev/null
```

Expected：`300  300`；`SELECT stock FROM voucher WHERE id=<vid>` 为 `0`；`redis-cli GET seckill:stock:<vid>` 为 `0`。

- [ ] **Step 9: 写 `docs/Week7-Day1-学习笔记.md`**

必须包含：测试环境（VM、单 uvicorn worker、容器化 MySQL/Redis）、方法（用户数/并发/时长）、两条实测数字表（商铺 QPS/P95；秒杀总请求/成功/avg/P95/QPS）、热缓存前提、与 W6 service 层基准的区别。

- [ ] **Step 10: 提交**

```bash
git add scripts/loadtest_setup.py scripts/locustfile.py scripts/loadtest_seckill.py \
  requirements-dev.txt docs/Week7-Day1-学习笔记.md
git commit -m "test: add reproducible load tests for shop and seckill"
sync
```

---

### Task 2: Docker 打包收口（Day2）

**Files:**
- Create: `.dockerignore`
- Modify: `Dockerfile`（CMD 去掉 `--reload`，加 `EXPOSE 9080`）
- Create: `docs/Week7-Day2-学习笔记.md`
- Test: `docker compose config` + `docker compose up -d --build` + 全量 pytest

**Interfaces:**
- `.dockerignore` 排除：`.venv/`、`.git/`、`__pycache__/`、`*.pyc`、`.env`、`.pytest_cache/`、`.superpowers/`、`docs/`。
- 镜像 CMD 变为 `["uvicorn","app.main:app","--host","0.0.0.0","--port","9080"]`；compose 的 chat 服务仍保留 `--reload`（开发用）。

- [ ] **Step 1: 写 `.dockerignore`**

- [ ] **Step 2: 修改 `Dockerfile` 的 CMD 并加 `EXPOSE 9080`**

- [ ] **Step 3: 校验 compose 配置**

```bash
cd ~/realtimehub && docker compose config -q && echo CONFIG_OK
```

Expected：`CONFIG_OK`，无报错。

- [ ] **Step 4: 重新构建并重建容器（保留数据卷）**

```bash
docker compose up -d --build 2>&1 | tail -5
docker compose ps
```

Expected：`chat` / `chat-consumer` / `order-consumer` / `redis` / `mysql` 全部 Up（redis/mysql healthy）。

- [ ] **Step 5: 冒烟验证**

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:9080/
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:9080/api/v1/shops/<shop_id>
```

Expected：两个 `200`。

- [ ] **Step 6: 验证镜像内容不含禁止文件**

```bash
docker run --rm realtimehub-chat:latest ls -a /code | head
```

Expected：没有 `.venv`、`.git`、`.env`（compose 的 `.:/code` 卷挂载会把宿主机目录盖进去，所以必须用 `docker run` 验证镜像本身）。

- [ ] **Step 7: 全量测试**

```bash
.venv/bin/python -m pytest tests/ -q
```

Expected：`95 passed`。

- [ ] **Step 8: 写 `docs/Week7-Day2-学习笔记.md` 并提交**

记录 `.dockerignore` 前后镜像体积对比（`docker images | grep realtimehub`）、重建过程、冒烟结果；说明"干净机器"验证的边界（本机保留数据卷，未做全盘清空）。

```bash
git add .dockerignore Dockerfile docs/Week7-Day2-学习笔记.md
git commit -m "build: slim docker context and drop reload from image cmd"
sync
```

---

### Task 3: GitHub Actions CI（Day3）

**Files:**
- Create: `.github/workflows/ci.yml`
- Create: `docs/Week7-Day3-学习笔记.md`

**Interfaces:**
- 工作流名 `CI`，在 `push` 到 `main` 与 `pull_request` 时触发。
- 服务容器：`redis:7`（6379）、`mysql:8.0`（3307→3306，库/账号同 compose）。
- 环境变量：`DATABASE_URL`、`REDIS_HOST=127.0.0.1`、`REDIS_PORT=6379`、`JWT_SECRET=ci-test-secret`、`SNOWFLAKE_MACHINE_ID=0`。
- 步骤：checkout → setup-python 3.11 → `pip install -r requirements-dev.txt` → `alembic upgrade head` → `pytest tests/ -q`。

- [ ] **Step 1: 写 `.github/workflows/ci.yml`**

MySQL 健康检查用 `--health-cmd="mysqladmin ping -h127.0.0.1 -uroot -prootpass"`；Redis 用 `--health-cmd="redis-cli ping"`。全部中文注释。

- [ ] **Step 2: 本地预演 CI 命令（用现有服务）**

```bash
cd ~/realtimehub && DATABASE_URL="mysql+aiomysql://app:apppass@127.0.0.1:3307/realtimehub" \
  REDIS_HOST=127.0.0.1 REDIS_PORT=6379 JWT_SECRET=ci-test-secret SNOWFLAKE_MACHINE_ID=0 \
  .venv/bin/alembic upgrade head && \
  DATABASE_URL="mysql+aiomysql://app:apppass@127.0.0.1:3307/realtimehub" \
  REDIS_HOST=127.0.0.1 REDIS_PORT=6379 JWT_SECRET=ci-test-secret SNOWFLAKE_MACHINE_ID=0 \
  .venv/bin/python -m pytest tests/ -q
```

Expected：迁移无报错；`95 passed`。

- [ ] **Step 3: 提交并推送**

```bash
git add .github/workflows/ci.yml docs/Week7-Day3-学习笔记.md
git commit -m "ci: run alembic and pytest on github actions"
sync
for i in 1 2 3 4; do out=$(timeout 60 git push 2>&1); rc=$?; echo "[推送 $i] rc=$rc | $(echo "$out" | tail -1)"; echo "$out" | grep -q "main -> main" && break; sleep 3; done
```

- [ ] **Step 4: 等待并核对 CI 结果**

```bash
curl -s "https://api.github.com/repos/tanbocreator/realtimehub/actions/runs?per_page=1" | grep -o '"status": "[^"]*"\|"conclusion": "[^"]*"\|"html_url": "[^"]*"' | head
```

Expected：`status: completed`、`conclusion: success`。若非 success，用同一组环境变量在本地复现并修复后重推。

- [ ] **Step 5: 写 `docs/Week7-Day3-学习笔记.md`**

记录工作流要点、CI 运行链接、绿勾截图式文字（run id / 耗时），以及 `alembic upgrade head` 从空库建表的验证意义。

- [ ] **Step 6: 提交文档（若上一步与工作流同一提交则跳过）**

```bash
git add docs/Week7-Day3-学习笔记.md && git commit -m "docs: record CI setup and result" && sync
```

---

### Task 4: README 与 W7 收尾（Day4–Day5）

**Files:**
- Create: `README.md`
- Create: `docs/assets/chat.png`（截图；若浏览器不可用则跳过并在 README 说明）
- Create: `docs/Week7-Day4-学习笔记.md`
- Create: `docs/Week7-Day5-学习笔记.md`

**Interfaces:**
- README 顺序固定：一句话介绍 → 截图/界面 → 架构图（Mermaid）→ 技术栈 → **技术取舍** → 实测数字 → 本地启动 → API/测试 → CI 徽章 → 未部署说明。
- 数字来源：Task 1 的商铺/秒杀实测 + W6 的同步 vs 异步基准（1000 并发）。

- [ ] **Step 1: 截取聊天页面截图**

```bash
"/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" --headless=new --disable-gpu \
  --window-size=1280,900 --screenshot="C:\Users\tanbo\AppData\Local\Temp\w7\chat.png" \
  "http://192.168.172.130:9080/"
```

验证 PNG 非空后上传到 VM：`ssh realtimehub-vm 'mkdir -p ~/realtimehub/docs/assets && cat > ~/realtimehub/docs/assets/chat.png' < /c/Users/tanbo/AppData/Local/Temp/w7/chat.png`。

- [ ] **Step 2: 写 `README.md`**

技术取舍至少覆盖：Cache Aside + 空值缓存/互斥锁/随机 TTL 各防什么；Lua 原子闸门防超卖；Stream 消费者组 vs List/Pub-Sub；乐观锁 `WHERE stock>0`；雪花 ID；订单事件四态与 XACK/XAUTOCLAIM；为什么不用 Celery。实测数字表格必须带测试条件（并发数、时长、热缓存前提）。**Live 地址一栏写"暂未部署（本地一键启动）"，不放假链接。**

- [ ] **Step 3: 本地启动命令自测**

```bash
cd ~/realtimehub && cp -n .env.example .env 2>/dev/null || true
docker compose up -d --build
.venv/bin/python -m scripts.seed_seckill
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:9080/
```

Expected：`200`；README 里的命令与实际一致。

- [ ] **Step 4: 加 CI 徽章并做最终验证**

README 顶部加：`![CI](https://github.com/tanbocreator/realtimehub/actions/workflows/ci.yml/badge.svg)`。

```bash
.venv/bin/python -m pytest tests/ -q     # 95 passed
docker compose config -q                 # 无输出
```

- [ ] **Step 5: 写 `docs/Week7-Day4-学习笔记.md` 与 `docs/Week7-Day5-学习笔记.md`**

Day4：README 结构与技术取舍写法；Day5：部署被跳过的原因、以后补部署的步骤清单（Render/Railway）、W7 周总结与验收三项（Live URL 标记为"按决定跳过"）。

- [ ] **Step 6: 提交并推送**

```bash
git add README.md docs/assets/chat.png docs/Week7-Day4-学习笔记.md docs/Week7-Day5-学习笔记.md
git commit -m "docs: add project readme with measured benchmarks"
sync
for i in 1 2 3 4; do out=$(timeout 60 git push 2>&1); rc=$?; echo "[推送 $i] rc=$rc | $(echo "$out" | tail -1)"; echo "$out" | grep -q "main -> main" && break; sleep 3; done
```

- [ ] **Step 7: 最终核对**

Expected：CI 对最新提交为 success；`git status` 干净；`git log --oneline -8` 能看到 W7 的 4 个左右提交；全量 95 passed。

---

## 自审记录

- **Spec 覆盖**：W7 学习计划的压测（Task 1）、Dockerfile/一键起（Task 2）、CI（Task 3）、README（Task 4）均有对应任务；部署按用户决定明确排除。
- **步骤扫描**：每个 Step 都给出命令或明确产物；无 TBD。
- **类型/命名一致**：`/tmp/realtimehub_loadtest.json` 的字段在 setup、locustfile、seckill 脚本三处一致；CI 变量与 compose 一致。
- **Review Focus 对应测试**：数据隔离（setup 只建新行）、热缓存预热（Step 3）、秒杀一致性（Step 8）、空库迁移（CI Step 1-2）、镜像内容与 CMD（Task 2 Step 6）。
- **比例**：计划长度与 W7 范围匹配，未预写 README 全文。
