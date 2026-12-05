# W5 Day2：雪花 ID 的唯一性与单调性
from app.core.snowflake import Snowflake


def test_ids_unique_and_monotonic():
    """同一生成器连续 10000 个 ID：唯一且单调递增。"""
    sf = Snowflake(machine_id=1)
    ids = [sf.next_id() for _ in range(10_000)]
    assert len(set(ids)) == 10_000
    assert ids == sorted(ids)


def test_different_machines_do_not_collide():
    """不同机器号在同一毫秒生成的 ID 不同（机器号参与位运算）。"""
    a = Snowflake(machine_id=1)
    b = Snowflake(machine_id=2)
    assert a.next_id() != b.next_id()
