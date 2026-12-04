# tests/test_security.py
# W2 Day2：密码哈希与 JWT 的基本性质测试
from app.core import security


def test_password_hash_roundtrip():
    """哈希不是明文；同一密码两次哈希不同（随机 salt）；校验正确。"""
    hashed = security.hash_password("s3cret-pass")
    assert hashed != "s3cret-pass"
    assert security.hash_password("s3cret-pass") != hashed
    assert security.verify_password("s3cret-pass", hashed) is True
    assert security.verify_password("wrong-pass", hashed) is False


def test_verify_password_with_bad_hash_returns_false():
    """库里存了非法哈希时不抛异常，按不匹配处理。"""
    assert security.verify_password("whatever", "not-a-bcrypt-hash") is False


def test_token_roundtrip():
    """签发的 token 能解出 sub（用户标识）。"""
    token = security.create_access_token("42")
    payload = security.decode_access_token(token)
    assert payload is not None
    assert payload["sub"] == "42"


def test_expired_token_rejected():
    """过期的 token 被拒绝（返回 None）。"""
    token = security.create_access_token("42", expires_minutes=-1)
    assert security.decode_access_token(token) is None


def test_tampered_token_rejected():
    """被篡改的 token 被拒绝（签名校验失败）。"""
    token = security.create_access_token("42")
    assert security.decode_access_token(token + "x") is None
