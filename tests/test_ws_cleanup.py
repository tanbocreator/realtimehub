# WS 清理回归：连接被取消/异常时也必须把自己从在线用户集合移除，
# 否则刷新后的同一账号会被 verify_user_for_room 当成“重复用户”拒绝。
import asyncio

import pytest

from app.chat.ws import stream as stream_mod


class FakeWS:
    def __init__(self, exc=None):
        self.exc = exc

    async def receive_json(self):
        if self.exc is not None:
            raise self.exc
        raise AssertionError("duplicate 连接不应进入 receive 循环")


def _patch(monkeypatch, added: int):
    calls = []

    async def fake_add(chat_info, pool):
        calls.append("add")
        return added

    async def fake_remove(chat_info, pool):
        calls.append("remove")

    async def fake_announce(pool, chat_info, action):
        calls.append(action)

    monkeypatch.setattr(stream_mod, "get_redis_pool", lambda: object())
    monkeypatch.setattr(stream_mod, "add_room_user", fake_add)
    monkeypatch.setattr(stream_mod, "remove_room_user", fake_remove)
    monkeypatch.setattr(stream_mod, "announce", fake_announce)
    return calls


def test_cancelled_connection_removes_room_user(monkeypatch):
    """ws_send 崩溃导致 gather 取消 ws_recieve 时，finally 必须清理在线用户。"""
    calls = _patch(monkeypatch, added=1)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            stream_mod.ws_recieve(
                FakeWS(asyncio.CancelledError()), {"username": "u", "room": "r"}
            )
        )

    assert "remove" in calls
    assert "connected" in calls
    assert "disconnected" in calls


def test_duplicate_connection_does_not_remove_existing_user(monkeypatch):
    """重复用户（add_room_user 返回 0）不能把别人的在线记录删掉。"""
    calls = _patch(monkeypatch, added=0)

    asyncio.run(
        stream_mod.ws_recieve(FakeWS(), {"username": "u", "room": "r"})
    )

    assert "remove" not in calls
    assert "disconnected" not in calls
