"""W7 Day1：商铺详情压测（热缓存）。

用法（仓库根目录）：
    .venv/bin/locust -f scripts/locustfile.py ShopUser \
      --headless -u 100 -r 100 -t 30s --host http://127.0.0.1:9080 \
      --csv /tmp/locust_shop --only-summary

说明：测试前必须先 GET 一次商铺详情，把数据放进 Redis 缓存；
否则测到的是"缓存未命中 + 回源 MySQL"的冷路径。
"""
import json
import os

from locust import HttpUser, constant, task

CONFIG_PATH = os.getenv("LOADTEST_CONFIG", "/tmp/realtimehub_loadtest.json")
with open(CONFIG_PATH, encoding="utf-8") as f:
    CONFIG = json.load(f)


class ShopUser(HttpUser):
    """持续请求商铺详情接口。"""

    wait_time = constant(0)   # 无等待，尽量打满 QPS

    @task
    def shop_detail(self):
        self.client.get(
            f"/api/v1/shops/{CONFIG['shop_id']}", name="/api/v1/shops/{id}"
        )
