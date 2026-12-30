from enum import Enum
from typing import Any
from datetime import timedelta

from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot.exception import ApiNotAvailable
from nonebot_plugin_alconna.uniseg import At, Text, UniMessage

from .base import (
    ExecutionResult,
    AdapterCapabilities,
    GroupAdapterExecutor,
    NormalizedJoinRequest,
)
from ..context.models import make_group_key
from ..context.extractor import resolve_qq_member_info

_QQ_EVENT_ID_REPLYABLE_EVENTS = frozenset(
    {
        "INTERACTION_CREATE",
        "GROUP_ADD_ROBOT",
        "GROUP_MEMBER_ADD",
    }
)
_QQ_MSG_ID_REPLYABLE_EVENTS = frozenset(
    {
        "GROUP_AT_MESSAGE_CREATE",
        "GROUP_MESSAGE_CREATE",
    }
)


def _is_non_replyable_event_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    if code == 40034027:
        return True
    msg = str(exc)
    return "40034027" in msg or "不能回复消息" in msg


def _call_event_str(event: Event, method_name: str) -> str:
    method = getattr(event, method_name, None)
    if not callable(method):
        return ""
    try:
        raw = method()
    except Exception:
        return ""
    if isinstance(raw, Enum):
        return str(raw.value)
    return str(raw) if raw is not None else ""


def _resolve_qq_reply_kwargs(
    *,
    reply_event: Event | None,
    event_id: str | None,
    msg_id: str | None,
) -> dict[str, Any]:
    """解析 QQ 官方消息接口可用的被动回复参数（非可回复事件不附带 event_id）"""
    if reply_event is None:
        if msg_id:
            return {"msg_id": str(msg_id)}
        if event_id:
            return {"event_id": str(event_id)}
        return {}

    event_name = _call_event_str(reply_event, "get_event_name")
    event_type = _call_event_str(reply_event, "get_type")

    if event_name in _QQ_MSG_ID_REPLYABLE_EVENTS or event_type == "message":
        resolved_msg_id = msg_id or getattr(reply_event, "id", None)
        return {"msg_id": str(resolved_msg_id)} if resolved_msg_id else {}

    if event_name in _QQ_EVENT_ID_REPLYABLE_EVENTS:
        resolved_event_id = event_id or getattr(reply_event, "event_id", None)
        return {"event_id": str(resolved_event_id)} if resolved_event_id else {}

    if event_name or event_type:
        # GROUP_JOIN_REQUEST 等系统通知事件不支持通过 event_id 被动回复，需改走主动消息
        return {"msg_id": str(msg_id)} if msg_id else {}

    # 兼容未实现 get_event_name / get_type 的轻量 mock 对象
    resolved_msg_id = msg_id or getattr(reply_event, "id", None)
    if resolved_msg_id:
        return {"msg_id": str(resolved_msg_id)}
    resolved_event_id = event_id or getattr(reply_event, "event_id", None)
    if resolved_event_id:
        return {"event_id": str(resolved_event_id)}
    return {}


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

    async def _render_message(
        self,
        bot: Bot,
        group_id: str,
        message: str | UniMessage,
        *,
        for_markdown: bool,
    ) -> tuple[str, bool]:
        if not isinstance(message, UniMessage):
            return message, False
        parts: list[str] = []
        has_at = False
        for seg in message:
            if isinstance(seg, Text):
                parts.append(seg.text)
            elif isinstance(seg, At) and seg.flag == "user" and seg.target:
                has_at = True
                if for_markdown:
                    parts.append(f"<@{seg.target}>")
                else:
                    meta = await resolve_qq_member_info(bot, group_id, str(seg.target))
                    parts.append(f"@{meta.username}" if meta.username else "新成员")
        return "".join(parts), has_at

    @staticmethod
    async def _call_with_reply_fallback(call_fn: Any, kwargs: dict[str, Any]) -> Any:
        try:
            return await call_fn(**kwargs)
        except Exception as exc:
            if "event_id" in kwargs and _is_non_replyable_event_error(exc):
                logger.info(
                    f"QQ event_id 不可用于回复消息，尝试无 event_id 主动推送: {exc}"
                )
                kwargs.pop("event_id", None)
                return await call_fn(**kwargs)
            raise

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
        reply_kwargs = _resolve_qq_reply_kwargs(
            reply_event=reply_event,
            event_id=event_id,
            msg_id=msg_id,
        )
        md_text, has_at = await self._render_message(
            bot, group_id, message, for_markdown=True
        )
        post_fn = getattr(bot, "post_group_messages", None)
        if has_at and post_fn is not None:
            from nonebot.adapters.qq.models.common import MessageMarkdown

            md_kwargs: dict[str, Any] = {
                "group_openid": group_id,
                "msg_type": 2,
                "markdown": MessageMarkdown(content=md_text),
                **reply_kwargs,
            }
            try:
                resp = await self._call_with_reply_fallback(post_fn, md_kwargs)
                sent_id = getattr(resp, "id", None) if resp is not None else None
                return ExecutionResult(
                    action="send_message",
                    success=True,
                    message_id=str(sent_id) if sent_id else None,
                    detail="sent via QQ official Markdown API",
                )
            except Exception as exc:
                logger.debug(f"QQ Markdown 消息发送失败，降级为纯文本消息: {exc}")

        plain, _ = await self._render_message(
            bot, group_id, message, for_markdown=False
        )
        kwargs: dict[str, Any] = {
            "group_openid": group_id,
            "message": plain,
            **reply_kwargs,
        }
        try:
            resp = await self._call_with_reply_fallback(
                bot.send_to_group,
                kwargs,  # type: ignore[attr-defined]
            )
        except Exception as exc:
            logger.warning(
                f"QQ send_to_group 失败（可能未开启主动消息或超出推送配额）: {exc}"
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

    async def send_join_approval_notice(
        self,
        bot: Bot,
        *,
        group_id: str,
        request_id: int,
        text: str,
        reply_event: Event | None = None,
        event_id: str | None = None,
    ) -> ExecutionResult:
        post = getattr(bot, "post_group_messages", None)
        bot_info = getattr(bot, "bot_info", None)
        intent = getattr(bot_info, "intent", None)
        interaction_disabled = getattr(
            bot_info, "use_websocket", False
        ) and not getattr(intent, "interaction", True)
        if (
            self.capabilities.button_interaction
            and callable(post)
            and not interaction_disabled
        ):
            try:
                from nonebot.adapters.qq.models.common import (
                    Action,
                    Button,
                    Permission,
                    RenderData,
                    InlineKeyboard,
                    MessageKeyboard,
                    MessageMarkdown,
                    InlineKeyboardRow,
                )

                buttons = [
                    Button(
                        id=f"gm_audit_{decision}",
                        render_data=RenderData(label=label, style=style),
                        action=Action(
                            type=1,
                            permission=Permission(type=1),
                            data=f"gm_audit:{decision}:{request_id}",
                            unsupport_tips="当前版本暂不支持审批按钮，请升级 QQ",
                        ),
                    )
                    for decision, label, style in (
                        ("approve", "通过", 1),
                        ("reject", "拒绝", 0),
                    )
                ]
                response = await self._call_with_reply_fallback(
                    post,
                    {
                        "group_openid": group_id,
                        "msg_type": 2,
                        "markdown": MessageMarkdown(
                            content=f"{text}\n处理：请管理员点击下方按钮。"
                        ),
                        "keyboard": MessageKeyboard(
                            content=InlineKeyboard(
                                rows=[InlineKeyboardRow(buttons=buttons)]
                            )
                        ),
                        **_resolve_qq_reply_kwargs(
                            reply_event=reply_event, event_id=event_id, msg_id=None
                        ),
                    },
                )
            except (ImportError, ApiNotAvailable) as exc:
                logger.debug(f"QQ 适配器不支持审批按钮，改用文字审批: {exc}")
            except Exception as exc:
                if getattr(exc, "code", None) not in {50056, 304057}:
                    raise
                logger.debug(f"QQ 审批卡片没有发送权限，改用文字审批: {exc}")
            else:
                message_id = getattr(response, "id", None)
                return ExecutionResult(
                    action="send_message",
                    message_id=str(message_id) if message_id else None,
                    detail="sent QQ join approval card",
                )

        return await super().send_join_approval_notice(
            bot,
            group_id=group_id,
            request_id=request_id,
            text=text,
            reply_event=reply_event,
            event_id=event_id,
        )

    async def send_verification_prompt(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        prompt_text: str | UniMessage,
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
        rendered_prompt, _ = await self._render_message(
            bot, group_id, prompt_text, for_markdown=True
        )
        try:
            from nonebot.adapters.qq.models.common import (
                Action,
                Button,
                Permission,
                RenderData,
                InlineKeyboard,
                MessageKeyboard,
                MessageMarkdown,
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
                                        unsupport_tips=(
                                            "当前版本暂不支持该按钮，请升级 QQ"
                                        ),
                                    ),
                                )
                            ]
                        )
                    ]
                )
            )
            kwargs: dict[str, Any] = {
                "group_openid": group_id,
                "msg_type": 2,
                "markdown": MessageMarkdown(content=rendered_prompt),
                "keyboard": keyboard,
                **_resolve_qq_reply_kwargs(
                    reply_event=reply_event,
                    event_id=event_id,
                    msg_id=msg_id,
                ),
            }
            resp = await self._call_with_reply_fallback(
                bot.post_group_messages,
                kwargs,  # type: ignore[attr-defined]
            )
            sent_id = getattr(resp, "id", None) if resp is not None else None
            return ExecutionResult(
                action="send_message",
                success=True,
                message_id=str(sent_id) if sent_id else None,
                detail="sent QQ button verification card",
            )
        except Exception as exc:
            logger.warning(f"QQ 按钮验证消息发送失败，自动降级为纯文本口令验证: {exc}")
            plain_prompt, _ = await self._render_message(
                bot, group_id, prompt_text, for_markdown=False
            )
            fallback_prompt = plain_prompt.replace(
                "请点击下方按钮完成入群验证",
                f"请发送验证口令 {button_token[:6]} 完成入群验证",
            )
            if button_token[:6] not in fallback_prompt:
                fallback_prompt = (
                    f"{fallback_prompt}\n"
                    f"(按钮发送受限，请直接发送验证口令: {button_token[:6]})"
                )
            return await self.send_group_message(
                bot,
                group_id=group_id,
                message=fallback_prompt,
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
        try:
            await bot.put_interaction(  # type: ignore[attr-defined]
                interaction_id=interaction_id,
                code=code,
            )
            return ExecutionResult(
                action="ack_interaction",
                success=True,
                detail=f"QQ interaction ack code={code}",
            )
        except Exception as exc:
            logger.warning(
                "QQ put_interaction 响应失败 "
                f"(interaction_id={interaction_id}, code={code}): {exc}"
            )
            return ExecutionResult(
                action="ack_interaction",
                success=False,
                detail=str(exc),
            )
