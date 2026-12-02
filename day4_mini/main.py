"""Day 4 示例：应用工厂 + APIRouter。

对应 FastAPI 官方文档 “Bigger Applications - Multiple Files” 章节的最小示例。
启动方式（在 ~/realtimehub 目录下）：
    .venv/bin/uvicorn day4_mini.main:app --reload --host 0.0.0.0 --port 8001

uvicorn 参数 "day4_mini.main:app" 拆开看：
    - day4_mini.main = 要导入的模块：包 day4_mini 下的 main.py
    - app           = 模块里的那个 FastAPI 实例（本文件最后一行赋值的变量）
"""

from fastapi import FastAPI

# 相对导入：开头的 "." 表示"当前包"（即 day4_mini），
# 等价于 from day4_mini.routers import users。
# 意思：从本包下的 routers 子包中，导入 users 模块。
from .routers import users


def create_app() -> FastAPI:
    """应用工厂：把"创建并配置 app"的所有步骤集中在这一个函数里。

    为什么不直接用 app = FastAPI()？三个好处：
    1. 测试友好：测试里可以多次调用 create_app()，每次拿到全新的 app，
       不同测试之间互不干扰。
    2. 配置可注入：以后可以改成 create_app(settings)，按环境给不同配置。
    3. 组装逻辑集中：include_router、中间件、启动/关闭逻辑都在这，
       一眼能看全整个应用是怎么组装起来的。
    """
    # 第一步：创建应用实例（title 会显示在 /docs 页面顶部）
    app = FastAPI(title="Day 4 - Bigger Applications")

    # 第二步：挂载路由。
    # users.py 里定义的 router 只是"一组接口的集合"，必须 include 到 app 上
    # 才会真正生效——不 include 的话，/users 下面的接口根本不存在。
    app.include_router(users.router)

    # 第三步：把组装好的 app 返回给调用方
    return app


# 模块级变量：uvicorn 的 "day4_mini.main:app" 取的就是这个对象。
# 注意变量名必须叫 app（冒号后面的名字要和这里一致）。
app = create_app()
