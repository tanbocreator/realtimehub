"""雪花 ID 生成器（W5）：41 位毫秒时间戳 + 10 位机器号 + 12 位序列。

为什么不用数据库自增 ID：
- 自增依赖单库写入，分库/多实例会冲突；雪花在应用侧生成、全局唯一
- 数值按时间趋势递增，天然适合做订单号（便于按时间范围检索/分片）

多进程部署：每个进程/实例必须通过环境变量 SNOWFLAKE_MACHINE_ID 使用不同机器号。
"""
import os
import threading
import time

# 自定义纪元（毫秒）：约 2023-11-14，使 41 位时间戳可用到 2093 年
DEFAULT_EPOCH_MS = 1_700_000_000_000

SEQUENCE_BITS = 12
MACHINE_ID_BITS = 10
MAX_SEQUENCE = (1 << SEQUENCE_BITS) - 1
MAX_MACHINE_ID = (1 << MACHINE_ID_BITS) - 1
MACHINE_SHIFT = SEQUENCE_BITS
# 时钟回拨容忍上限：超过则报错（避免生成重复 ID 或长时间阻塞）
CLOCK_BACK_LIMIT_MS = 5_000


class Snowflake:
    """线程安全的雪花 ID 生成器。"""

    def __init__(self, machine_id: int = 1, epoch_ms: int = DEFAULT_EPOCH_MS):
        if not 0 <= machine_id <= MAX_MACHINE_ID:
            raise ValueError("machine_id out of range")
        self._machine_id = machine_id
        self._epoch_ms = epoch_ms
        self._sequence = 0
        self._last_ms = -1
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls) -> "Snowflake":
        """从环境变量 SNOWFLAKE_MACHINE_ID 读取机器号（多实例部署必须互不相同）。"""
        return cls(machine_id=int(os.getenv("SNOWFLAKE_MACHINE_ID", "1")))

    def next_id(self) -> int:
        """生成下一个 ID（单调递增、全局唯一）。"""
        with self._lock:
            now = int(time.time() * 1000)
            if now < self._last_ms:
                back = self._last_ms - now
                if back > CLOCK_BACK_LIMIT_MS:
                    # 大幅回拨：直接失败（调用方可降级/告警），避免重复 ID
                    raise RuntimeError(f"clock moved backwards by {back}ms")
                # 小回拨：按上一毫秒继续（最多 4096 个序列）
                now = self._last_ms
            if now == self._last_ms:
                self._sequence = (self._sequence + 1) & MAX_SEQUENCE
                if self._sequence == 0:
                    # 同毫秒序列用尽：等到下一毫秒
                    while now <= self._last_ms:
                        time.sleep(0.001)
                        now = int(time.time() * 1000)
            else:
                self._sequence = 0
            self._last_ms = now
            return (
                ((now - self._epoch_ms) << (MACHINE_ID_BITS + SEQUENCE_BITS))
                | (self._machine_id << MACHINE_SHIFT)
                | self._sequence
            )


# 进程级默认生成器（机器号来自环境变量；单进程开发默认 1）
_default = Snowflake.from_env()


def next_order_id() -> int:
    """生成订单号（雪花 ID）。"""
    return _default.next_id()
