# Day 1 学习笔记：装环境 + 摸 Redis

> 记录于 2026-11-29。目标：虚拟机里搭好开发环境，用 Docker Compose 起 Redis + MySQL，亲手摸一遍 Redis 数据类型。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| Docker Engine（非 Desktop、非 WSL2） | ✅ 29.8.0 + Compose v5.5.1，用户加入 docker 组（免 sudo） |
| Python 3.11+ 与 uv | ✅ Python 3.12.3 + uv 0.13.10 |
| 仓库放进虚拟机 | ✅ `~/realtimehub`（tanbocreator/realtimehub） |
| docker-compose.yml（redis:7 + mysql:8，带 healthcheck） | ✅ 两个容器 healthy |
| Windows 访问虚拟机 | ✅ NAT 直连 `http://192.168.172.130:<端口>`，无需端口转发 |
| redis-cli 练手 | ✅ SET/GET/HSET/HGETALL/SADD/ZADD/ZRANGE 全部跑通 |

## 二、核心概念

### 1. 镜像 / 容器 / 数据卷

- **镜像（image）**：模板/安装包，如 `redis:7`
- **容器（container）**：镜像跑起来的实例，可以起很多个
- **数据卷（volume）**：持久化存储，**删容器数据也不丢**（MySQL 数据就放这里）

### 2. Docker Compose

一个 YAML 描述多个服务，一条命令启动：

```yaml
services:
  redis:
    image: redis:7
    ports: ["127.0.0.1:6379:6379"]   # 宿主机端口:容器端口
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]   # 健康检查命令
      interval: 5s
```

关键字段：
- `ports`：`"宿主机端口:容器端口"`——容器内部端口不变，只改宿主机映射
- `healthcheck`：定期在容器里执行命令，结果决定 healthy/unhealthy
- `volumes`：把数据卷挂到容器目录
- `depends_on + condition: service_healthy`：等依赖健康了再启动

### 3. 端口绑定的安全原则

- `127.0.0.1:6379:6379`：只绑本机回环，**只有虚拟机自己能访问**（数据库的正确做法）
- `0.0.0.0:9080:9080`：绑所有网卡，Windows/局域网才能访问（应用端口才这样开）

### 4. Redis 四种数据类型

| 类型 | 适合存什么 | 示例命令 |
|---|---|---|
| **String** | 缓存值、计数器、token | `SET greeting "hello"` / `GET greeting` |
| **Hash** | 对象（多个字段），可单独读写字段 | `HSET user:1 name "alice" age 18` / `HGETALL user:1` |
| **Set** | 无序去重集合（标签、在线用户） | `SADD tags "python" "redis"` |
| **ZSET** | 带分数排序（排行榜） | `ZADD rank 100 "alice" 90 "bob"` / `ZRANGE rank 0 -1 WITHSCORES` |

> ⚠️ `ZRANGE` 默认**升序**：分数低的在前（bob 90 在 alice 100 前面）。

## 三、常用操作

```bash
cd ~/realtimehub
docker compose up -d       # 启动
docker compose ps          # 看状态（healthy 才算就绪）
docker compose logs -f     # 看日志
docker compose stop        # 停止

# 进 redis-cli
docker exec -it realtimehub-redis redis-cli
```

## 四、踩过的坑

1. **容器里的 localhost 指的是容器自己**——代码里连 Redis 要写服务名 `redis`
2. **端口暴露**——数据库端口绑 `127.0.0.1`，别绑 `0.0.0.0`
3. **6379 被占**——apt 装的原生 redis-server 先停用：`sudo systemctl disable --now redis-server`
4. **3306 冲突**——宿主机还有另一套 MySQL，本项目改为 `127.0.0.1:3307:3306`
5. **healthcheck 的意义**——`docker ps` 看到 healthy 再跑后续命令，避免"容器起来了但服务没就绪"

## 五、Day 1 之后的调整（补充记录）

- 2026-11-30：MySQL 宿主机端口改为 **3307**（3306 让给另一套 MySQL）；那套 MySQL 后来独立成 compose 项目 `~/mew`（容器名 `mew`，数据卷 `mysql_data`）
- 所有容器设置 `restart: unless-stopped`：VM 重启后自动拉起，不用手动开

## 六、自测清单

- [ ] 镜像、容器、数据卷分别是什么？删容器数据会丢吗？
- [ ] `ports: "127.0.0.1:6379:6379"` 三段的含义？为什么数据库不绑 0.0.0.0？
- [ ] String / Hash / Set / ZSET 各适合存什么？
- [ ] compose 里 healthcheck 是干什么的？
- [ ] 容器里为什么不能写 localhost 连 Redis？
