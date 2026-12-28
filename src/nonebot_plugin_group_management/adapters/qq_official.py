from typing import Any
from datetime import timedelta

from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna.uniseg import At, Text, UniMessage

from .base import (
    ExecutionResult,
    AdapterCapabilities,
    GroupAdapterExecutor,
    NormalizedJoinRequest,
)
from ..context.models import make_group_key
from ..context.extractor import resolve_qq_member_info


def normalize_qq_join_request(bot: Bot, event: Any) -> NormalizedJoinRequest:
    adapter_name = bot.adapter.get_name()
    group_id = str(event.group_openid)
    user_id = str(event.member_openid)
    verify_info = getattr(event, "verify_info", None)
    comment = ""
    qa_pairs: list[tuple[str, str]] = []
    if verify_info is not None:
        comment = str(getattr(verify_info, "verify_message", "") or "")
        for qa in getattr(verify_info, "review_qa_list", None) or []:
            qa_pairs.append((str(qa.question), str(qa.answer)))
    auto_approved = getattr(event, "auto_approved", None)
    strategy_id = (
        str(getattr(auto_approved, "strategy_id", ""))
        if auto_approved is not None
        else None
    )
    return NormalizedJoinRequest(
        adapter_name=adapter_name,
        bot_self_id=str(bot.self_id),
        group_id=group_id,
        group_key=make_group_key(adapter_name, group_id),
        user_id=user_id,
        username=str(getattr(event, "username", "") or user_id),
        request_token=str(event.join_request_id),
        sub_type="add",
        comment=comment,
        qa_pairs=qa_pairs,
        risk_tips=getattr(event, "risk_tips", None),
        is_bot=bool(getattr(event, "bot", False)),
        apply_source=str(getattr(event, "apply_source", "self_apply")),
        auto_approved_strategy_id=strategy_id,
        event_id=getattr(event, "event_id", None),
    )


class QQOfficialExecutor(GroupAdapterExecutor):
    """QQ 官方 Bot API 执行器（适配 nonebot-adapter-qq 1.7.4+）"""

    adapter_name = "QQ"
    capabilities = AdapterCapabilities(
        adapter_name="QQ",
        approve_join_request=True,
        list_join_requests=True,
        mute=True,
        kick=True,
        ban=True,
        delete_message=True,
        button_interaction=True,
        passive_reply_only=True,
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
        await bot.approval_join_request(  # type: ignore[attr-defined]
            group_id=group_id,
            member_openid=user_id,
            op="approve" if approve else "decline",
            join_request_id=request_token or None,
            reject_reason=reason if not approve else None,
            add_to_member_blacklist=add_blacklist if not approve else None,
        )
        return ExecutionResult(
            action="approve_join" if approve else "reject_join",
            success=True,
            detail=f"QQ approval_join_request op={'approve' if approve else 'decline'}",
        )

    async def mute_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        duration_sec: int,
    ) -> ExecutionResult:
        from nonebot.adapters.qq.models.qq import SetMemberMuteState

        if duration_sec <= 0:
            return await self.unmute_member(bot, group_id=group_id, user_id=user_id)
        member_state = SetMemberMuteState(
            op="add",
            member_openid=user_id,
            mute_expire_at=timedelta(seconds=duration_sec),
        )
        await bot.set_group_members_mute(  # type: ignore[attr-defined]
            group_id=group_id,
            members=[member_state],
        )
        return ExecutionResult(
            action="mute",
            success=True,
            detail=f"QQ muted {user_id} for {duration_sec}s",
        )

    async def unmute_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
    ) -> ExecutionResult:
        from nonebot.adapters.qq.models.qq import SetMemberMuteState

        member_state = SetMemberMuteState(
            op="del",
            member_openid=user_id,
        )
        await bot.set_group_members_mute(  # type: ignore[attr-defined]
            group_id=group_id,
            members=[member_state],
        )
        return ExecutionResult(
            action="unmute",
            success=True,
            detail=f"QQ unmuted {user_id}",
        )

    async def kick_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        reject_future: bool = False,
    ) -> ExecutionResult:
        await bot.batch_remove_group_members(  # type: ignore[attr-defined]
            group_openid=group_id,
            member_openids=[user_id],
            add_to_member_blacklist=bool(reject_future),
        )
        return ExecutionResult(
            action="kick",
            success=True,
            detail=f"QQ removed {user_id} blacklist={reject_future}",
        )

    async def ban_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        reason: str | None = None,
    ) -> ExecutionResult:
        await bot.batch_remove_group_members(  # type: ignore[attr-defined]
            group_openid=group_id,
            member_openids=[user_id],
            add_to_member_blacklist=True,
        )
        await bot.post_group_member_blacklist(  # type: ignore[attr-defined]
            group_openid=group_id,
            op="add",
            member_openids=[user_id],
        )
        return ExecutionResult(
            action="ban",
            success=True,
            detail=f"QQ banned and blacklisted {user_id}",
        )

    async def delete_message(
        self,
        bot: Bot,
        *,
        group_id: str,
        message_id: str,
        event: Event | None = None,
    ) -> ExecutionResult:
        await bot.delete_group_message(  # type: ignore[attr-defined]
            group_openid=group_id,
            message_id=message_id,
        )
        return ExecutionResult(
            action="delete_message",
            success=True,
            message_id=message_id,
            detail=f"QQ deleted message {message_id}",
        )

    async def _render_plain_message(
        self, bot: Bot, group_id: str, message: str | UniMessage
    ) -> str:
        if not isinstance(message, UniMessage):
            return message
        parts: list[str] = []
        for seg in message:
            if isinstance(seg, Text):
                parts.append(seg.text)
            elif isinstance(seg, At) and seg.flag == "user" and seg.target:
                meta = await resolve_qq_member_info(bot, group_id, str(seg.target))
                if meta.username:
                    parts.append(f"@{meta.username}")
        return "".join(parts)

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
        plain = await self._render_plain_message(bot, group_id, message)
        resolved_event_id = event_id or (
            getattr(reply_event, "event_id", None) if reply_event is not None else None
        )
        resolved_msg_id = msg_id or (
            getattr(reply_event, "id", None) if reply_event is not None else None
        )
        kwargs: dict[str, Any] = {
            "group_openid": group_id,
            "message": plain,
        }
        if resolved_msg_id:
            kwargs["msg_id"] = str(resolved_msg_id)
        elif resolved_event_id:
            kwargs["event_id"] = str(resolved_event_id)
        try:
            resp = await bot.send_to_group(**kwargs)  # type: ignore[attr-defined]
        except Exception as exc:
            logger.warning(
                f"QQ send_to_group 失败（可能超出主动推送配额或缺少回复ID）: {exc}"
            )
            return ExecutionResult(
                action="send_message",
                success=False,
                degraded=True,
                detail=str(exc),
            )
        sent_id = getattr(resp, "id", None) if resp is not None else None
        return ExecutionResult(
            action="send_message",
            success=True,
            message_id=str(sent_id) if sent_id else None,
            detail="sent via QQ official API",
        )

    async def send_verification_prompt(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        prompt_text: str,
        button_token: str | None = None,
        reply_event: Event | None = None,
        event_id: str | None = None,
        msg_id: str | None = None,
    ) -> ExecutionResult:
        if not button_token:
            return await self.send_group_message(
                bot,
                group_id=group_id,
                message=prompt_text,
                reply_event=reply_event,
                event_id=event_id,
                msg_id=msg_id,
            )
        try:
            from nonebot.adapters.qq.models.common import (
                Action,
                Button,
                Permission,
                RenderData,
                InlineKeyboard,
                MessageKeyboard,
                InlineKeyboardRow,
            )

            keyboard = MessageKeyboard(
                content=InlineKeyboard(
                    rows=[
                        InlineKeyboardRow(
                            buttons=[
                                Button(
                                    id="gm_verify_btn",
                                    render_data=RenderData(
                                        label="点击完成入群验证",
                                        visited_label="已提交验证",
                                        style=1,
                                    ),
                                    action=Action(
                                        type=1,
                                        permission=Permission(
                                            type=0,
                                            specify_user_ids=[user_id],
                                        ),
                                        data=f"gm_verify:{button_token}",
                                    ),
                                )
                            ]
                        )
                    ]
                )
            )
            kwargs: dict[str, Any] = {
                "group_openid": group_id,
                "msg_type": 0,
                "content": prompt_text,
                "keyboard": keyboard,
            }
            resolved_event_id = event_id or (
                getattr(reply_event, "event_id", None)
                if reply_event is not None
                else None
            )
            resolved_msg_id = msg_id or (
                getattr(reply_event, "id", None) if reply_event is not None else None
            )
            if resolved_msg_id:
                kwargs["msg_id"] = str(resolved_msg_id)
            elif resolved_event_id:
                kwargs["event_id"] = str(resolved_event_id)
            resp = await bot.post_group_messages(**kwargs)  # type: ignore[attr-defined]
            sent_id = getattr(resp, "id", None) if resp is not None else None
            return ExecutionResult(
                action="send_message",
                success=True,
                message_id=str(sent_id) if sent_id else None,
                detail="sent QQ button verification card",
            )
        except Exception as exc:
            logger.debug(f"QQ 按钮验证消息发送失败，自动降级为纯文本: {exc}")
            return await self.send_group_message(
                bot,
                group_id=group_id,
                message=(
                    f"{prompt_text}\n"
                    f"(按钮发送受限，请直接发送验证口令: {button_token[:6]})"
                ),
                reply_event=reply_event,
                event_id=event_id,
                msg_id=msg_id,
            )

    async def ack_interaction(
        self,
        bot: Bot,
        *,
        interaction_id: str,
        code: int = 0,
    ) -> ExecutionResult:
        await bot.put_interaction(  # type: ignore[attr-defined]
            interaction_id=interaction_id,
            code=code,
        )
        return ExecutionResult(
            action="ack_interaction",
            success=True,
            detail=f"QQ interaction ack code={code}",
        )
