from nonebot import logger, require, get_driver
from nonebot.plugin import PluginMetadata, inherit_supported_adapters
from nonebot.adapters import Bot

require("nonebot_plugin_uninfo")
require("nonebot_plugin_alconna")
require("nonebot_plugin_localstore")
require("nonebot_plugin_apscheduler")

from .config import Config
from .storage import get_db
from .scheduler import remove_scheduler_jobs, register_scheduler_jobs
from .web.mount import mount_web_app

__plugin_meta__ = PluginMetadata(
    name="通用群管理机器人",
    description=(
        "分层式通用群管理插件：支持双阶段进群验证、进群欢迎、自动回复、"
        "违禁词、反垃圾、阶梯惩罚与内置 Web 管理后台。"
    ),
    usage=(
        "群管指令以 /gm 开头（仅管理员/群主/SUPERUSER 可用）：\n"
        "/gm status | audit | verify | welcome | reply | "
        "banword | antispam | punish | web\n"
        "Web 管理后台默认挂载于 /gm-admin（需要 FastAPI Driver）。"
    ),
    type="application",
    homepage="https://github.com/owner/nonebot-plugin-group-management",
    config=Config,
    supported_adapters=inherit_supported_adapters(
        "nonebot_plugin_alconna", "nonebot_plugin_uninfo"
    ),
    extra={"author": "owner <owner@gmail.com>"},
)

# 注册事件管线与 Alconna 指令
from . import commands as commands
from . import handlers as handlers
from .commands import gm_cmd as gm_cmd

_driver = get_driver()


@_driver.on_startup
async def _on_startup() -> None:
    await get_db().init_db()
    register_scheduler_jobs()
    mount_web_app()
    logger.info("[GroupManagement] 插件初始化完成")


@_driver.on_bot_connect
async def _on_bot_connect(bot: Bot) -> None:
    if bot.adapter.get_name() != "QQ":
        return
    bot_info = getattr(bot, "bot_info", None)
    intent = getattr(bot_info, "intent", None)
    if getattr(bot_info, "use_websocket", False) and intent is not None:
        if not getattr(intent, "interaction", False):
            logger.warning(
                "[GroupManagement] 检测到 QQ Bot WebSocket 模式未开启 "
                "intents.interaction（默认关闭），点击验证按钮将无法收到 "
                "INTERACTION_CREATE 事件并提示“请求第三方失败”；"
                "请在 QQ_BOTS 中设置 intent.interaction=true。"
            )


@_driver.on_shutdown
async def _on_shutdown() -> None:
    remove_scheduler_jobs()
    await get_db().close()
