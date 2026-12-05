# W5 Day2/审查修复：雪花 ID 唯一性、机器号可配置、时钟回拨保护
import pytest

import app.core.snowflake as sfmod
from app.core.snowflake import Snowflake


def test_ids_unique_and_monotonic():
    sf = Snowflake(machine_id=1)
    ids = [sf.next_id() for _ in range(10_000)]
    assert len(set(ids)) == 10_000
    assert ids == sorted(ids)


def test_machine_id_is_embedded_in_bits():
    """机器号必须真的参与位运算（只比较两个 ID 不够强）。"""
    sf = Snowflake(machine_id=5)
    assert ((sf.next_id() >> 12) & 0x3FF) == 5


def test_from_env_uses_machine_id(monkeypatch):
    """多进程部署：机器号必须可经环境变量注入，否则订单号会碰撞。"""
    monkeypatch.setenv("SNOWFLAKE_MACHINE_ID", "7")
    sf = Snowflake.from_env()
    assert ((sf.next_id() >> 12) & 0x3FF) == 7


def test_clock_back_beyond_limit_raises(monkeypatch):
    """时钟回拨超过阈值：必须报错（而不是静默生成可能重复/阻塞的 ID）。"""
    sf = Snowflake(machine_id=1)
    fake = {"t": 1000.0}
    monkeypatch.setattr(sfmod.time, "time", lambda: fake["t"])
    sf.next_id()
    fake["t"] = 1000.0 - 10        # 回拨 10 秒 > 阈值
    with pytest.raises(RuntimeError):
        sf.next_id()
