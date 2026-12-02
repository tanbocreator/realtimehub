# Day 4 学习笔记：包与路由（FastAPI Bigger Applications）

> 记录于 2026-12-02。目标：学 Python 包/模块/import、FastAPI 应用工厂、APIRouter；抄官方 "Bigger Applications" 最小示例。

## 一、今天学到了什么

### 1. 为什么要拆代码

`chat.py` 是 400 行单文件：路由、WebSocket、Redis 读写、模板渲染全挤在一起。拆成"包 + 路由文件"是官方推荐的大项目组织方式，也是 Day 5 拆 `chat.py` 的预演。

### 2. 模块 vs 包

| 概念 | 定义 | 例子 |
|---|---|---|
| **模块 module** | 一个 `.py` 文件 | `main.py`、`users.py` |
| **包 package** | 一个目录 + `__init__.py` | `day4_mini/`、`routers/` |

- `__init__.py` 的作用：告诉 Python"这个目录是包，可以 import"。内容可以是空的（我们只放了一行注释）。
- 完整导入路径：`包.子包.模块`，如 `day4_mini.routers.users`

### 3. import 的几种写法

```python
import day4_mini.main                  # 整个模块：day4_mini.main.create_app()
from day4_mini.main import create_app  # 只拿一个对象
from .routers import users             # 相对导入：. = 当前包（day4_mini）
```

**`.` 的含义**：`from .routers import users` ≡ `from day4_mini.routers import users`，只能在包内部使用。

### 4. APIRouter = 迷你 FastAPI

```python
# routers/users.py
router = APIRouter(prefix="/users", tags=["users"])

@router.get("/")              # 实际路径 = /users/
async def read_users(): ...
```

```python
# main.py
app.include_router(users.router)   # 必须挂到 app 上才生效
```

- `prefix`：本文件所有路由自动加前缀
- `tags`：`/docs` 里按组显示
- 一个功能一个 router 文件（users.py、auth.py、messages.py…），main.py 只负责组装

### 5. 应用工厂 create_app()

```python
def create_app() -> FastAPI:
    app = FastAPI(title="Day 4 - Bigger Applications")
    app.include_router(users.router)
    return app

app = create_app()
```

好处：
- 测试时可以多次 `create_app()`，互不干扰
- 配置可以参数化注入
- 组装逻辑集中在一个函数里，一眼看全

uvicorn 的 `day4_mini.main:app` 含义：导入 `day4_mini.main` 模块，取其中 `app` 对象。

### 6. 路由匹配顺序（今天真实踩的坑）

```python
@router.get("/me")             # ① 静态路由必须在前
@router.get("/{username}")     # ② 动态路由在后
```

FastAPI 按注册顺序匹配。若 `/{username}` 在前，访问 `/users/me` 会被它吃掉（username="me"）。

实测验证：
```
/users/me   → {"username":"fakecurrentuser"}   ✅
/users/rick → {"username":"rick"}              ✅
OpenAPI 路由表：['/users/', '/users/me', '/users/{username}']
```

## 二、文件结构

```
day4_mini/
├── __init__.py       # 标记包（一行说明）
├── main.py           # 应用工厂 create_app() + include_router
└── routers/
    ├── __init__.py
    └── users.py      # APIRouter(prefix="/users", tags=["users"])
```

## 三、怎么操作

### 启动

```bash
cd ~/realtimehub
.venv/bin/uvicorn day4_mini.main:app --reload --host 0.0.0.0 --port 8001
```

### 浏览器验证（Windows 侧）

- http://192.168.172.130:8001/docs ← 看 "users" 分组
- http://192.168.172.130:8001/users/
- http://192.168.172.130:8001/users/me
- http://192.168.172.130:8001/users/任意名字

### 小技巧

- 改代码保存即热重载（`--reload`）
- 停服务：在运行终端 Ctrl+C；远程起的后台进程用 `pkill -f "[u]vicorn day4_mini"`（**方括号技巧**：避免 pkill 匹配到脚本自身命令行导致 SSH 自杀）

## 四、今天踩的环境坑（已解决，记下来）

| 现象 | 原因 | 解法 |
|---|---|---|
| VM 里服务都正常监听，但 Windows 连不上任何 TCP 端口（ping 却通） | Windows 上 **VMware NAT Service 自行停止** | 管理员启动：`Start-Service 'VMware NAT Service'` |
| 远程脚本执行后 SSH 直接断（exit 255） | `pkill -f "uvicorn day4_mini"` 匹配到脚本自身命令行，把自己杀了 | 用 `pkill -f "[u]vicorn day4_mini"` |
| git push 随机失败（SSH banner exchange 超时） | 当前代理节点 SSH 握手不稳定 | 重试循环，通常 1-3 次内成功 |

## 五、自测清单

- [ ] 模块和包的区别？`__init__.py` 是干什么的？
- [ ] `from .routers import users` 里的 `.` 指什么？
- [ ] APIRouter 和 FastAPI 什么关系？为什么必须 `include_router` 才生效？
- [ ] `/users/me` 为什么必须写在 `/users/{username}` 前面？
- [ ] 应用工厂 `create_app()` 相比直接 `app = FastAPI()` 有什么好处？
- [ ] 能说清 `day4_mini.main:app` 这个 uvicorn 参数的含义

## 六、明日预告（Day 5）

**拆 core**：
- 建 `app/` 骨架：`app/main.py`、`app/core/config.py`、`app/core/redis.py`
- 把 `chat.py` 里的配置读取和 Redis 连接池**原样搬过去，不改逻辑**
- 连接池"每次请求新建"的毛病先记 TODO，W2 再修

今天学的包、路由、工厂，明天全部用上。
