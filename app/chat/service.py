"""聊天域服务层：房间与成员查询（W3 Day1）、加入房间（W9 登录界面）。"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.models import Room, RoomMember

DEFAULT_ROOM = "chat:1"   # 注册后自动加入的默认演示房间


async def is_room_member(db: AsyncSession, room_name: str, user_id: int) -> bool:
    """判断 user_id 是否 room_name 的成员（房间不存在 → False）。

    注意：WS 侧传的是房间名（如 "chat:1"），不是 room 表主键；
    先按 name 找到 room.id，再查成员关系（room_member 有联合唯一约束）。
    """
    room_id = await db.scalar(select(Room.id).where(Room.name == room_name))
    if room_id is None:
        return False
    member_id = await db.scalar(
        select(RoomMember.id).where(
            RoomMember.room_id == room_id, RoomMember.user_id == user_id
        )
    )
    return member_id is not None


async def join_room(db: AsyncSession, room_name: str, user_id: int) -> bool:
    """把用户加入房间（幂等）；房间不存在时返回 False（不自动建房间）。"""
    room_id = await db.scalar(select(Room.id).where(Room.name == room_name))
    if room_id is None:
        return False
    member_id = await db.scalar(
        select(RoomMember.id).where(
            RoomMember.room_id == room_id, RoomMember.user_id == user_id
        )
    )
    if member_id is None:
        db.add(RoomMember(room_id=room_id, user_id=user_id))
        await db.commit()
    return True
