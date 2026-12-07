# W7 Day 2 学习笔记：Docker 打包收口

> 记录于 2026-12-06。目标：`docker compose up` 能在一台干净机器上起来，镜像里不夹带虚拟环境、git 和密钥，运行时不要热重载。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| 新增 `.dockerignore` | ✅ 排除 `.venv/`、`.git/`、`__pycache__/`、`.pytest_cache/`、`.env`、`.superpowers/`、`docs/` |
| 修改镜像 CMD | ✅ 去掉 `--reload`，加 `EXPOSE 9080`；开发热重载只保留在 compose 的 `command` 里 |
| 镜像内容核对 | ✅ `docker run --rm realtimehub-chat:latest` 里 `/code` 仅 **1.3MB**，无 `.venv/.git/.env` |
| 重建与冒烟 | ✅ `docker compose up -d --build` 成功；5 个容器全部 Up；`/` 与商铺接口均 200 |
| 全量测试 | ✅ **95 passed** |

**提交：** `build: slim docker context and drop reload from image cmd`

## 二、改了什么、为什么

### 1. `.dockerignore`

之前没有它，`COPY . .` 会把宿主机仓库里的所有东西都打进镜像上下文——包括 `.venv`（几百 MB）、`.git`、`.env`（密钥！）。新增后镜像里的 `/code` 只有 1.3MB（应用代码 + 模板 + 迁移 + 脚本）。

**验证方式**：compose 把宿主机目录挂到 `/code`，所以不能 `docker exec` 看容器；必须用 `docker run --rm <镜像> ls -a /code` 验证镜像本身。

### 2. Dockerfile CMD

```dockerfile
EXPOSE 9080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "9080"]
```

`--reload` 是开发热重载：它监视文件、起额外的 reloader 进程，生产/演示环境不该带。compose 的 chat 服务仍保留覆盖命令：

```yaml
command: ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "9080", "--reload"]
```

这样"镜像默认生产、compose 开发"两不误。

### 3. 镜像体积说明

镜像总大小约 **849MB**，但 `/code` 只有 1.3MB，`site-packages` 约 111MB——大头是 `python:3.11-alpine` 基础镜像和在 Dockerfile 里安装的编译工具链（gcc/musl-dev 等）。要再瘦身需要多阶段构建（builder 装依赖 → runtime 只拷 site-packages）；W7 不做，记为后续可选项。

## 三、重建与冒烟

```text
docker compose config -q                     → CONFIG_OK
docker compose up -d --build                 → 镜像重建成功
docker compose ps                            → chat / chat-consumer / order-consumer / redis / mysql 全部 Up
curl http://127.0.0.1:9080/                  → 200
curl http://127.0.0.1:9080/api/v1/shops/2    → 200
pytest tests/ -q                             → 95 passed
```

一个坑：`docker compose up -d --build` 只重建了 chat，两个 consumer 仍跑着旧镜像（它们用 `image: realtimehub-chat:latest`，但 compose 没因 tag 更新自动重建）。用 `docker compose up -d --force-recreate chat-consumer order-consumer` 手动重建后一致。

## 四、"干净机器"验证的边界

本机只做了"容器重建 + 数据卷保留"的验证，没有第二台机器做全盘干净安装。可复现性依据：

- 镜像完全由 `Dockerfile + requirements.txt` 构建；
- 服务依赖、环境变量、健康检查、数据卷都写在 `docker-compose.yml`；
- `.env.example` 给出本机开发所需的最小配置。

在新机器上：`cp .env.example .env`（改 JWT_SECRET）→ `docker compose up -d --build`，即可。

## 五、补充：compose 自动迁移服务

干净机器的空数据库只有"库"没有"表"；原 compose 只启动应用，不会执行 Alembic。补一个一次性服务：

```yaml
migrate:
  image: realtimehub-chat:latest
  command: ["alembic", "upgrade", "head"]
  environment:
    - DATABASE_URL=mysql+aiomysql://app:apppass@mysql:3306/realtimehub
  volumes: [".:/code"]
  depends_on:
    mysql:
      condition: service_healthy
  restart: "no"
```

chat / chat-consumer / order-consumer 都加 `migrate: condition: service_completed_successfully`，确保建表后才启动。

**空库验证**：新建 `realtimehub_empty` → `docker compose run --rm -e DATABASE_URL=... migrate` → `information_schema` 表数量 **11** → 删除测试库。现在 `docker compose up -d --build` 才真正是一条命令从零启动。

**提交：** `build: run alembic migrations automatically on compose up`

## 六、面试一句话

> 镜像用 `.dockerignore` 把虚拟环境、git 和 `.env` 排除在构建上下文外，运行 CMD 不带热重载，开发用 compose 覆盖；`docker compose up -d --build` 一条命令拉起 Web + 两个消费者 + MySQL + Redis，并用一次性 migrate 服务自动建表。
