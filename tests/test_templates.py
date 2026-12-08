# 模板安全回归：用户可控数据不得通过 innerHTML 渲染（防存储型 XSS）
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(name: str) -> str:
    return (ROOT / "templates" / name).read_text(encoding="utf-8")


def test_chat_user_list_uses_text_content():
    """聊天页用户列表必须用 textContent（username 来自客户端，可带 HTML）。"""
    src = _read("chat.html")
    # 禁止把服务端返回的用户列表整体当 HTML 插入
    assert "userListEl.innerHTML = data" not in src
    # 每个用户名必须通过 textContent 写入
    assert "nameEl.textContent = user" in src


def test_chat_page_uses_login_form_not_token_input():
    """聊天页必须是登录/注册界面，不能把 JWT 当成用户输入框暴露出来。"""
    src = _read("chat.html")
    assert 'name="token"' not in src
    assert 'type="password"' in src


def test_moderator_room_list_uses_text_content():
    """管理页房间/用户列表必须用 textContent。"""
    src = _read("moderator_chat.html")
    assert "room_list.innerHTML" not in src
    assert "room_list.textContent" in src
