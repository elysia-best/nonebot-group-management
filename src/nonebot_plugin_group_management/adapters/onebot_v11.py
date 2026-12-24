from typing import Any

from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna.uniseg import Target, UniMessage

from .base import (
    ExecutionResult,
    AdapterCapabilities,
    GroupAdapterExecutor,
    NormalizedJoinRequest,
)
from ..context.models import make_group_key


def _extract_receipt_message_id(receipt: Any) -> str | None:
    if receipt is None:
        return None
    msg_ids = getattr(receipt, "msg_ids", None)
    if msg_ids:
        first = msg_ids[0]
        if isinstance(first, dict):
            val = first.get("message_id")
            if val is not None:
                return str(val)
        elif first is not None:
            return str(first)
    if isinstance(receipt, dict) and receipt.get("message_id") is not None:
        return str(receipt["message_id"])
    return None


def normalize_onebot_v11_join_request(bot: Bot, event: Any) -> NormalizedJoinRequest:
    adapter_name = bot.adapter.get_name()
    group_id = str(event.group_id)
    user_id = str(event.user_id)
    return NormalizedJoinRequest(
        adapter_name=adapter_name,
        bot_self_id=str(bot.self_id),
        group_id=group_id,
        group_key=make_group_key(adapter_name, group_id),
        user_id=user_id,
        username=user_id,
        request_token=str(event.flag),
        sub_type=str(getattr(event, "sub_type", "add") or "add"),
        comment=str(getattr(event, "comment", "") or ""),
        apply_source="invited"
        if getattr(event, "sub_type", "") == "invite"
        else "self_apply",
    )


class OneBotV11Executor(GroupAdapterExecutor):
    """OneBot V11 协议适配器执行器"""

    adapter_name = "OneBot V11"
    capabilities = AdapterCapabilities(
        adapter_name="OneBot V11",
        approve_join_request=True,
        list_join_requests=False,
        mute=True,
        kick=True,
        ban=True,
        delete_message=True,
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
        kwargs: dict[str, Any] = {
            "flag": request_token,
            "sub_type": sub_type or "add",
            "approve": approve,
        }
        if not approve and reason:
            kwargs["reason"] = reason
        await bot.call_api("set_group_add_request", **kwargs)
        return ExecutionResult(
            action="approve_join" if approve else "reject_join",
            success=True,
            detail=f"OneBot V11 set_group_add_request approve={approve}",
        )

    async def mute_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        duration_sec: int,
    ) -> ExecutionResult:
        await bot.call_api(
            "set_group_ban",
            group_id=int(group_id),
            user_id=int(user_id),
            duration=max(int(duration_sec), 0),
        )
        return ExecutionResult(
            action="mute",
            success=True,
            detail=f"muted {user_id} for {duration_sec}s",
        )

    async def unmute_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
    ) -> ExecutionResult:
        await bot.call_api(
            "set_group_ban",
            group_id=int(group_id),
            user_id=int(user_id),
            duration=0,
        )
        return ExecutionResult(
            action="unmute",
            success=True,
            detail=f"unmuted {user_id}",
        )

    async def kick_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        reject_future: bool = False,
    ) -> ExecutionResult:
        await bot.call_api(
            "set_group_kick",
            group_id=int(group_id),
            user_id=int(user_id),
            reject_add_request=bool(reject_future),
        )
        return ExecutionResult(
            action="kick",
            success=True,
            detail=f"kicked {user_id} reject_future={reject_future}",
        )

    async def ban_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        reason: str | None = None,
    ) -> ExecutionResult:
        return await self.kick_member(
            bot,
            group_id=group_id,
            user_id=user_id,
            reject_future=True,
        )

    async def delete_message(
        self,
        bot: Bot,
        *,
        group_id: str,
        message_id: str,
        event: Event | None = None,
    ) -> ExecutionResult:
        await bot.call_api("delete_msg", message_id=int(message_id))
        return ExecutionResult(
            action="delete_message",
            success=True,
            message_id=message_id,
            detail=f"deleted msg {message_id}",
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
        mid = _extract_receipt_message_id(receipt)
        return ExecutionResult(
            action="send_message",
            success=True,
            message_id=mid,
            detail="sent via OneBot V11",
        )

    async def list_groups(self, bot: Bot) -> list[dict[str, Any]]:
        try:
            raw = await bot.call_api("get_group_list")
        except Exception as exc:
            logger.warning(f"OneBot V11 get_group_list 失败: {exc}")
            return []
        if not isinstance(raw, list):
            return []
        groups: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            gid = item.get("group_id")
            if gid is None:
                continue
            groups.append(
                {
                    "group_id": str(gid),
                    "group_name": str(item.get("group_name") or ""),
                }
            )
        return groups
