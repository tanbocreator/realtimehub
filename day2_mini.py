# Day 2 最小示例：一个 FastAPI 应用，只有一个接口
#
# 启动方式（在 ~/realtimehub 目录下）：
#   .venv/bin/uvicorn day2_mini:app --reload --host 0.0.0.0 --port 8000
#       day2_mini = 本文件名（模块名，不带 .py）
#       app       = 下面创建的那个 FastAPI 实例
#       --reload  = 改代码自动重启（学习时很方便）
#
# 打开 http://<虚拟机IP>:8000/docs 可以看自动生成的接口文档并直接测试

from fastapi import FastAPI

# 创建 FastAPI 应用实例。
# 可以理解为"注册所有接口的登记处"——后面每个 @app.get 都会登记到它上面。
app = FastAPI(title="Realtimehub Day 2")


# @app.get("/hello") 是"路由装饰器"，把下面的函数注册成一个 HTTP 接口：
#   - @app.get  = 只接受 HTTP GET 方法的请求
#   - "/hello"  = 路径；浏览器访问 http://IP:8000/hello 就会执行下面的函数
@app.get("/hello")
def hello():
    # 函数返回一个 Python 字典。
    # FastAPI 会自动做三件事：
    #   1) 把字典序列化成 JSON 字符串
    #   2) 设置响应头 Content-Type: application/json
    #   3) 返回状态码 200（成功）
    # 所以浏览器里看到的不是 Python 代码，而是 {"message": ..., "day": 2}
    return {"message": "hello, realtimehub!", "day": 2}
