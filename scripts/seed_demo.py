"""演示数据种子（W3）：建房间 chat:1/2/3、用户 alice/bob、拉进 chat:1，打印 token。

用法（仓库根目录）：.venv/bin/python -m scripts.seed_demo
幂等：重复运行不会重复建数据。
"""
import asyncio

from sqlalchemy import select

from app.auth.models import User
from app.auth.schemas import UserRegister
from app.auth.service import register_user
from app.chat.models import Room, RoomMember
from app.core.security import create_access_token
from app.db.base import AsyncSessionLocal, engine

ROOMS = ["chat:1", "chat:2", "chat:3"]
DEMO_USERS = [
    ("alice", "13000001001", "secret123"),
    ("bob", "13000001002", "secret123"),
    ("moderator", "13000001003", "secret123"),   # 管理员（昵称 moderator）
]


async def _seed():
    async with AsyncSessionLocal() as db:
        # 1) 房间（幂等）
        for name in ROOMS:
            exists = await db.scalar(select(Room.id).where(Room.name == name))
            if exists is None:
                db.add(Room(name=name))
        await db.commit()

        # 2) 用户（幂等）
        users = {}
        for nickname, phone, pwd in DEMO_USERS:
            user = await db.scalar(select(User).where(User.phone == phone))
            if user is None:
                user = await register_user(
                    db, UserRegister(phone=phone, password=pwd, nickname=nickname)
                )
            users[nickname] = user

        # 3) 成员关系：alice/bob 加入 chat:1（幂等）
        room_id = await db.scalar(select(Room.id).where(Room.name == "chat:1"))
        for user in users.values():
            member = await db.scalar(
                select(RoomMember.id).where(
                    RoomMember.room_id == room_id,
                    RoomMember.user_id == user.id,
                )
            )
            if member is None:
                db.add(RoomMember(room_id=room_id, user_id=user.id))
        await db.commit()

        # 4) 打印 token（粘贴到浏览器页面输入框）
        for nickname, user in users.items():
            print(f"{nickname} token: {create_access_token(str(user.id))}")


async def main() -> None:
    """入口：无论成功还是异常，都释放数据库引擎连接。"""
    try:
        await _seed()
    finally:
        await engine.dispose()


if __name__ == "__main__":

    asyncio.run(main())
