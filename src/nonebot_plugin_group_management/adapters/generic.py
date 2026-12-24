from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna.uniseg import Target, UniMessage, message_recall

from .base import ExecutionResult, AdapterCapabilities, GroupAdapterExecutor


class GenericFallbackExecutor(GroupAdapterExecutor):
    """通用跨平台降级执行器（基于 nonebot-plugin-alconna uniseg）"""

    adapter_name = "*"
    capabilities = AdapterCapabilities(
        adapter_name="Generic",
        approve_join_request=False,
        list_join_requests=False,
        mute=False,
        kick=False,
        ban=False,
        delete_message=False,
        button_interaction=False,
        passive_reply_only=False,
    )

    async def handle_join_request(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        request_token: str,
        sub_type: str = "add",
        approve: bool = True,
        reason: str | None = None,
        add_blacklist: bool = False,
    ) -> ExecutionResult:
        action_name = "approve_join" if approve else "reject_join"
        detail = (
            f"adapter {bot.adapter.get_name()} does not support "
            f"native join approval ({action_name})"
        )
        logger.info(detail)
        return ExecutionResult(
            action=action_name,
            success=False,
            supported=False,
            degraded=True,
            detail=detail,
        )

    async def mute_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        duration_sec: int,
    ) -> ExecutionResult:
        detail = f"adapter {bot.adapter.get_name()} does not support mute"
        return ExecutionResult(
            action="mute",
            success=False,
            supported=False,
            degraded=True,
            detail=detail,
        )

    async def unmute_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
    ) -> ExecutionResult:
        detail = f"adapter {bot.adapter.get_name()} does not support unmute"
        return ExecutionResult(
            action="unmute",
            success=False,
            supported=False,
            degraded=True,
            detail=detail,
        )

    async def kick_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        reject_future: bool = False,
    ) -> ExecutionResult:
        detail = f"adapter {bot.adapter.get_name()} does not support kick"
        return ExecutionResult(
            action="kick",
            success=False,
            supported=False,
            degraded=True,
            detail=detail,
        )

    async def ban_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        reason: str | None = None,
    ) -> ExecutionResult:
        detail = f"adapter {bot.adapter.get_name()} does not support ban"
        return ExecutionResult(
            action="ban",
            success=False,
            supported=False,
            degraded=True,
            detail=detail,
        )

    async def delete_message(
        self,
        bot: Bot,
        *,
        group_id: str,
        message_id: str,
        event: Event | None = None,
    ) -> ExecutionResult:
        try:
            await message_recall(message_id, bot=bot)
            return ExecutionResult(
                action="delete_message",
                success=True,
                supported=True,
                message_id=message_id,
                detail="recalled via uniseg",
            )
        except Exception as exc:
            return ExecutionResult(
                action="delete_message",
                success=False,
                supported=False,
                degraded=True,
                detail=str(exc),
            )

    async def send_group_message(
        self,
        bot: Bot,
        *,
        group_id: str,
        message: str | UniMessage,
        reply_event: Event | None = None,
        event_id: str | None = None,
        msg_id: str | None = None,
    ) -> ExecutionResult:
        uni_msg = UniMessage.text(message) if isinstance(message, str) else message
        target = Target.group(group_id)
        receipt = await uni_msg.send(target=target, bot=bot)
        mid: str | None = None
        if receipt is not None and getattr(receipt, "msg_ids", None):
            first = receipt.msg_ids[0]
            if isinstance(first, dict) and first.get("message_id") is not None:
                mid = str(first["message_id"])
            elif first is not None:
                mid = str(first)
        return ExecutionResult(
            action="send_message",
            success=True,
            message_id=mid,
            detail=f"sent via generic uniseg ({bot.adapter.get_name()})",
        )
