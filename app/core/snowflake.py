"""雪花 ID 生成器（W5）：41 位毫秒时间戳 + 10 位机器号 + 12 位序列。

为什么不用数据库自增 ID：
- 自增依赖单库写入，分库/多实例会冲突；雪花在应用侧生成、全局唯一
- 数值按时间趋势递增，天然适合做订单号（便于按时间范围检索/分片）
"""
import threading
import time

# 自定义纪元（毫秒）：约 2023-11-14，使 41 位时间戳可用到 2093 年
DEFAULT_EPOCH_MS = 1_700_000_000_000

SEQUENCE_BITS = 12
MACHINE_ID_BITS = 10
MAX_SEQUENCE = (1 << SEQUENCE_BITS) - 1
MAX_MACHINE_ID = (1 << MACHINE_ID_BITS) - 1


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

    def next_id(self) -> int:
        """生成下一个 ID（单调递增、全局唯一）。"""
        with self._lock:
            now = int(time.time() * 1000)
            if now < self._last_ms:
                # 简单时钟回拨自愈：按上一毫秒继续（生产可告警）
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
                | (self._machine_id << SEQUENCE_BITS)
                | self._sequence
            )


# 进程级默认生成器（订单号用）
_default = Snowflake(machine_id=1)


def next_order_id() -> int:
    """生成订单号（雪花 ID）。"""
    return _default.next_id()
