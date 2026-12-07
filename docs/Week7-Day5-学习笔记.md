# W7 Day 5 学习笔记：部署决定与 W7 收尾

> 记录于 2026-12-07。目标：记录"为什么暂不部署"、以后要部署时怎么做，以及 W7 的最终验收。

## 一、部署决定

**结论：W7 暂不做云部署（用户 2026-12-06 决定）。**

原因：

- 云部署需要注册第三方平台账号（Railway / Render / Fly.io），部分需要国际信用卡；这一步只能由账号持有人完成。
- 免费实例会休眠、有额度限制，面试时链接可能已失效——把简历成败押在 Live URL 上不划算。
- 项目真正的竞争力在三条主线（实时通信 / 缓存三兄弟 / 秒杀防超卖）+ 实测数字 + 能讲清楚，README 与 CI 已经把工程化信号补齐。
- 8 周计划的 W7 验收里，"Live URL"一项按此决定标记为**跳过**；README 如实写"暂未部署"，不放假链接。

## 二、以后要补部署时的步骤清单

### 方案 A：Railway（最省事）

1. GitHub 登录 Railway，新建 Project → Deploy from GitHub repo（选 `tanbocreator/realtimehub`）。
2. 添加 **MySQL** 与 **Redis** 服务；记下连接信息。
3. Web 服务环境变量：
   - `DATABASE_URL=mysql+aiomysql://<user>:<pass>@<host>:<port>/<db>`
   - `REDIS_HOST` / `REDIS_PORT`（或按平台提供的连接串拆分）
   - `JWT_SECRET=<随机长串>`
   - `SNOWFLAKE_MACHINE_ID=1`
4. 启动命令：`sh -c "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT"`。
5. 用同一镜像再加两个 Worker 服务：
   - `python -u -m app.chat.consumer`（machine id 2）
   - `python -u -m app.seckill.order_consumer`（machine id 3）
6. 验证：`/docs` 可开；注册登录；发消息后 MySQL 有行；秒杀返回 queued 且订单最终落库。

### 方案 B：Render + Aiven MySQL

- Render：Docker Web Service + Render Key Value（Redis）；
- MySQL 用 Aiven 免费实例（免费额度以官网为准）；
- 同样需要两个 Worker 服务与迁移步骤。

### 部署时容易踩的坑

- 平台注入的 `PORT` 不是 9080，启动命令要用 `$PORT`；
- 托管 MySQL 的连接串通常是 `mysql://`，要改成 `mysql+aiomysql://` 给应用、`mysql+pymysql://` 给 Alembic（env.py 会自动换驱动）；
- WebSocket 需要平台支持长连接；
- 免费实例休眠后首次请求很慢，面试前提前唤醒；
- `JWT_SECRET` 必须换随机值，不能沿用默认。

## 三、W7 最终验收

| 验收项 | 结果 |
|---|---|
| 压测有真实数字 | ✅ 商铺 100 并发：QPS 781 / P95 190ms / 0 失败；秒杀 300 用户：QPS 138 / P95 768ms，订单与库存一致 |
| Docker 一键起 | ✅ `docker compose up -d --build` 拉起 Web + 两个消费者 + MySQL + Redis；migrate 服务自动建表（空库 11 张表） |
| CI 绿 | ✅ GitHub Actions run #3/#4 success（约 74s） |
| README | ✅ 一句话 / 截图 / 架构图 / 技术栈 / 技术取舍 / 实测数字 / 本地启动 / 接口 / 测试 |
| Live URL | ⏭️ 按决定跳过，README 如实说明 |

## 四、W7 学到的三个工程点

1. **压测要打穿容量边界**：100 并发第一轮打出 1186 个 500，根因是 Redis 池上限 50；调成 200 后同样的负载 0 失败。数字要带条件。
2. **CI 要复刻干净环境**：本地 `python -m pytest` 能过，CI 的 `pytest` console script 却因 `sys.path` 不含仓库根而 `import app` 失败（退出码 4）。用全新 venv + 空库复现后，`pytest.ini` 的 `pythonpath = .` 修复。
3. **一键启动要包含迁移**：`docker compose up` 不等于"表已建好"；加一次性 `migrate` 服务并让应用与消费者等它成功，才算真正的一条命令启动。

## 五、面试一句话

> 压测用 locust 和 HTTP 脚本测出真实 QPS/P95，并借压测发现并修复了 Redis 连接池上限；CI 用 GitHub Actions 服务容器从空库跑 Alembic + pytest；部署因账号/免费额度原因暂缓，README 如实标注，项目可用 Docker Compose 一条命令本地运行。
