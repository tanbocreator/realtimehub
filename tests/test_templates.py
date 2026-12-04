# 模板安全回归：用户可控数据不得通过 innerHTML 渲染（防存储型 XSS）
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(name: str) -> str:
    return (ROOT / "templates" / name).read_text(encoding="utf-8")


def test_chat_user_list_uses_text_content():
    """聊天页用户列表必须用 textContent（username 来自客户端，可带 HTML）。"""
    src = _read("chat.html")
    assert "user_list.innerHTML = data['users']" not in src
    assert "user_list.textContent = data['users']" in src


def test_moderator_room_list_uses_text_content():
    """管理页房间/用户列表必须用 textContent。"""
    src = _read("moderator_chat.html")
    assert "room_list.innerHTML" not in src
    assert "room_list.textContent" in src
