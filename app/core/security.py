"""安全工具（W2 Day2）：密码哈希 + JWT 签发/校验。

- 密码：bcrypt——只存哈希，永不存明文；每次哈希都带随机 salt
- JWT：PyJWT 签发/校验（HS256），密钥与有效期来自配置
"""
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.core.config import settings


def hash_password(password: str) -> str:
    """对明文密码做 bcrypt 哈希，返回可入库的字符串（含算法与 salt）。"""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """校验明文密码与库里哈希是否匹配（格式非法按不匹配处理）。"""
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(subject: str, expires_minutes: int | None = None) -> str:
    """签发 JWT：sub=用户标识，exp=过期时间（默认取配置）。"""
    expire_minutes = expires_minutes or settings.jwt_expire_minutes
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "iat": now,
        "exp": now + timedelta(minutes=expire_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict | None:
    """校验并解析 JWT；过期 / 被篡改 / 格式错误都返回 None。"""
    try:
        # jwt.decode 会自动校验 exp（过期抛 ExpiredSignatureError）
        return jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
    except jwt.PyJWTError:
        return None
