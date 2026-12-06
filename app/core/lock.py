"""分布式锁（W6 Day1）：SET NX EX 加锁；Lua 比较 token 后安全释放。

为什么释放要用 Lua：
- 直接 DEL：A 的业务超时 → 锁自动过期 → B 拿到锁 → A 迟到的 DEL 会删掉 B 的锁
- GET 对比 + DEL 两步：对比与删除之间仍可能被插队（非原子）
- Lua 脚本在 Redis 内原子执行"比较 + 删除"，只有锁仍属于自己才删
"""
import uuid

# 释放锁的原子脚本：值等于自己的 token 才删除
RELEASE_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""


async def acquire_lock(redis, key: str, ttl_seconds: int = 10) -> str | None:
    """加锁：SET key token NX EX ttl。成功返回 token，已被占用返回 None。"""
    token = uuid.uuid4().hex
    ok = await redis.set(key, token, nx=True, ex=ttl_seconds)
    return token if ok else None


async def release_lock_naive(redis, key: str, token: str | None) -> None:
    """第 1 版（错误示范）：直接 DEL——锁过期被别人拿到后会误删别人的锁。"""
    await redis.delete(key)


async def release_lock(redis, key: str, token: str | None) -> bool:
    """第 2 版（正确）：Lua 原子比较 token 再删除；非本人/None 返回 False。"""
    if not token:
        return False
    return bool(await redis.eval(RELEASE_LUA, 1, key, token))
