# Day 2 学习笔记：HTTP 与 SQL 最小闭环

> 记录于 2026-12-01。目标：用 FastAPI 写一个最小 HTTP 接口，在 MySQL 里完成建表/插入/查询，把"浏览器 → Python 函数 → JSON"和 SQL 两条线跑通。

## 一、FastAPI 最小应用（day2_mini.py）

代码（带注释，`~/realtimehub/day2_mini.py`）：

```python
from fastapi import FastAPI

app = FastAPI(title="Realtimehub Day 2")

@app.get("/hello")
def hello():
    return {"message": "hello, realtimehub!", "day": 2}
```

逐段解释：
- `FastAPI()`：创建应用实例，所有接口都登记在它上面
- `@app.get("/hello")`：路由装饰器，把下面的函数注册成 **GET /hello** 接口
- 函数返回 Python 字典 → FastAPI 自动做三件事：序列化成 JSON、设置 `Content-Type: application/json`、返回状态码 200

启动：

```bash
cd ~/realtimehub
.venv/bin/uvicorn day2_mini:app --reload --host 0.0.0.0 --port 8000
```

uvicorn 参数：
- `day2_mini`：模块名（文件名去掉 .py）
- `app`：模块里的 FastAPI 实例变量名
- `--reload`：改代码自动重启（学习神器）
- `--host 0.0.0.0`：绑所有网卡（否则 Windows 访问不到）
- `--port 8000`：端口

打开 **http://192.168.172.130:8000/docs**：FastAPI 自动生成的 Swagger 文档，可以直接点 "Try it out" 调接口。

## 二、请求链路（验收要能口述）

```
浏览器输入 http://192.168.172.130:8000/hello
        │ ① 发出 HTTP GET 请求（方法+路径+头）
        ▼
虚拟机里的 uvicorn（服务器）接收
        │ ② 交给 FastAPI（框架）
        ▼
FastAPI 按路由表匹配到 @app.get("/hello") → 调用 hello() 函数
        │ ③ 函数返回 Python 字典
        ▼
FastAPI 序列化成 JSON + 状态码 200 + Content-Type: application/json
        ▼
浏览器显示 {"message": "hello, realtimehub!", "day": 2}
```

## 三、MySQL 基础操作

进 MySQL（容器方式）：

```bash
docker exec -it realtimehub-mysql mysql -uroot -prootpass realtimehub
```

然后敲三条（实际执行结果）：

```sql
CREATE TABLE user (
  id INT PRIMARY KEY AUTO_INCREMENT,   -- 主键 + 自动递增
  phone VARCHAR(20),
  nickname VARCHAR(50)
);

INSERT INTO user (phone, nickname) VALUES ('13800000000', 'alice');

SELECT * FROM user WHERE phone = '13800000000';
-- 结果：id=1, phone=13800000000, nickname=alice
```

## 四、主键（PRIMARY KEY）的作用

1. **唯一标识**一行数据：`id=1` 精确指向 alice，不会和别的行混淆
2. **自动建索引**：按主键查是快速查找（不需要全表扫描）
3. **AUTO_INCREMENT**：插入时不用自己编 id，数据库自动递增分配
4. **外键关联的基础**：以后消息表要用 `user_id` 引用用户，靠的就是主键

## 五、Windows 侧验证

- http://192.168.172.130:8000/hello → 看到 JSON
- http://192.168.172.130:8000/docs → Swagger 文档
- 两条都能访问 = "Windows 浏览器 ↔ VM 里 FastAPI ↔ MySQL"最小闭环打通

## 六、自测清单

- [ ] 能口述"浏览器输入网址 → 我的函数被调用 → JSON 返回"的完整链路
- [ ] 主键是干什么的？四个作用能说出来吗？
- [ ] uvicorn 命令里 `day2_mini:app` 的含义？
- [ ] 为什么启动要加 `--host 0.0.0.0`？
- [ ] FastAPI 自动把字典变成 JSON，这一步是谁做的？

## 七、明日预告（Day 3）

跑通原项目 `redis-streams-fastapi-chat`：两个浏览器窗口互发消息，亲眼看到消息进 Redis Stream。
