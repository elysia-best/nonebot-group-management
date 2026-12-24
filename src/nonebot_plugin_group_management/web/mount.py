import nonebot
from fastapi import FastAPI
from nonebot import logger

from .auth import ensure_credentials
from .router import create_web_app
from ..config import get_config

_mounted = False


def mount_web_app() -> bool:
    """将 Web 管理后台子应用挂载到 NoneBot FastAPI Driver"""
    global _mounted
    cfg = get_config()
    if not cfg.gm_web_enable or _mounted:
        return False

    try:
        app = nonebot.get_app()
    except Exception as exc:
        logger.warning(f"[GroupManagement Web] 获取 ASGI App 失败，跳过挂载: {exc}")
        return False

    if not isinstance(app, FastAPI):
        logger.warning(
            "[GroupManagement Web] 当前 Driver 不是 FastAPI，已跳过后台挂载"
            "（不影响机器人核心功能）。"
        )
        return False

    ensure_credentials()
    mount_path = "/" + cfg.gm_web_path.strip("/")
    sub_app = create_web_app()
    app.mount(mount_path, sub_app, name="nonebot_group_management_admin")
    _mounted = True
    logger.info(f"[GroupManagement Web] 管理后台已挂载至路径: {mount_path}")
    return True
