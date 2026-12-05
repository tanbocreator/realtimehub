# W4 Day5 审查修复：Stream 保留容量必须足够覆盖消费者停机窗口
from app.chat.ws.stream import STREAM_MAX_LEN


def test_stream_max_len_covers_consumer_downtime():
    """消费者停机期间消息只在 Stream 缓冲：容量需远大于演示期 1000。"""
    assert STREAM_MAX_LEN >= 100_000
