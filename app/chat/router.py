"""聊天域页面路由：/（聊天页）与 /moderator（管理员页）。

原样搬自 chat.py（W1 Day 7）；页面行为不变。
"""
import os
import socket

from fastapi import APIRouter, Request
from starlette.templating import Jinja2Templates

# 页面模板（相对仓库根目录的 templates/ 查找）
router = APIRouter()
templates = Jinja2Templates(directory="templates")

# 页面里展示的服务端口（原样搬自 chat.py）
PORT = 9080


def get_local_ip():
    """
    copy and paste from
    https://stackoverflow.com/questions/166506/finding-local-ip-addresses-using-pythons-stdlib
    """
    if os.environ.get('CHAT_HOST_IP', False):
        return os.environ['CHAT_HOST_IP']
    try:
        ip = [l for l in (
            [ip for ip in socket.gethostbyname_ex(socket.gethostname())[2] if
             not ip.startswith("127.")][:1], [
                [(s.connect(('8.8.8.8', 53)), s.getsockname()[0], s.close()) for s
                 in
                 [socket.socket(socket.AF_INET, socket.SOCK_DGRAM)]][0][1]]) if l][
            0][
            0]
    except OSError as e:
        print(e)
        return '127.0.0.1'

    return ip


@router.get("/")
async def chat_page(request: Request):
    """聊天页面：返回 templates/chat.html（原 / 路由行为不变）。"""
    return templates.TemplateResponse("chat.html",
                                      {"request": request,
                                       "ip": get_local_ip(),
                                       "port": PORT})


@router.get("/moderator")
async def moderator_page(request: Request):
    """管理员页面：返回 templates/moderator_chat.html（原 /moderator 行为不变）。"""
    return templates.TemplateResponse("moderator_chat.html",
                                      {"request": request,
                                       "ip": get_local_ip(),
                                       "port": PORT})
