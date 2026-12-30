import re

from nonebot import logger, on_notice
from nonebot.adapters import Bot, Event

from ..context import extract_context
from ..services import get_service
from ..storage.schemas import ActionPlan, ActionType, PlannedAction

interaction_matcher = on_notice(priority=4, block=False)


def _extract_interaction_user_id(event: Event) -> str:
    uid = getattr(event, "group_member_openid", None) or getattr(
        event, "user_openid", None
    )
    if uid:
        return str(uid)
    try:
        return str(event.get_user_id())
    except Exception:
        return ""


@interaction_matcher.handle()
async def handle_qq_interaction(bot: Bot, event: Event) -> None:
    if bot.adapter.get_name() != "QQ":
        return
    if event.get_event_name() != "INTERACTION_CREATE":
        return

    data = getattr(event, "data", None)
    resolved = getattr(data, "resolved", None) if data is not None else None
    button_data = str(getattr(resolved, "button_data", "") or "")
    interaction_id = str(getattr(event, "id", "") or "")
    if not button_data or not interaction_id:
        return

    logger.debug(f"收到 QQ 按钮交互事件: id={interaction_id}, data={button_data}")
    service = get_service()
    executor = service.registry.get_executor(bot)

    if button_data.startswith("gm_verify:"):
        token = button_data.removeprefix("gm_verify:")
        raw_user_id = _extract_interaction_user_id(event)
        outcome = await service.verification.submit_button_token(token, raw_user_id)
        if outcome is None:
            await executor.ack_interaction(bot, interaction_id=interaction_id, code=1)
            return

        # 必须在 3 秒内先响应 PUT /interactions/{id}，再做群信息/成员信息等外部查询
        await executor.ack_interaction(bot, interaction_id=interaction_id, code=0)

        ctx = await extract_context(bot, event)
        display_name = outcome.username or (ctx.user_name if ctx else raw_user_id)
        group_name = ctx.group_name if ctx else outcome.group_id
        if (
            ctx
            and ctx.user_name
            and ctx.user_name != raw_user_id
            and not outcome.username
        ):
            display_name = ctx.user_name

        await service.execute_and_log_plan(
            bot,
            group_key=outcome.group_key,
            group_id=outcome.group_id,
            plan=outcome.plan,
            user_id=outcome.user_id,
            event=event,
            event_id=ctx.event_id if ctx else getattr(event, "event_id", None),
        )
        if outcome.should_welcome:
            settings = await service.repo.get_group_settings(outcome.group_key)
            if settings.welcome.enabled and settings.welcome.wait_for_verify:
                await service.trigger_welcome(
                    bot,
                    group_key=outcome.group_key,
                    group_id=outcome.group_id,
                    group_name=group_name,
                    user_id=outcome.user_id,
                    user_name=display_name,
                    event=event,
                    event_id=ctx.event_id if ctx else getattr(event, "event_id", None),
                )
        return

    if button_data.startswith("gm_audit:"):
        match = re.fullmatch(
            r"gm_audit:(approve|reject):([1-9][0-9]{0,18})", button_data
        )
        if match is None or not getattr(event, "group_openid", None):
            await executor.ack_interaction(bot, interaction_id=interaction_id, code=1)
            return
        await executor.ack_interaction(bot, interaction_id=interaction_id, code=0)
        ctx = await extract_context(bot, event)
        if ctx is None or not ctx.is_admin:
            return
        approve = match[1] == "approve"
        request_id = int(match[2])
        ok, detail, _ = await service.decide_join_request_by_id(
            request_id,
            approve=approve,
            operator_id=ctx.user_id,
            bot=bot,
            group_key=ctx.group_key,
        )
        decision_text = "已通过" if approve else "已拒绝"
        text = (
            f"申请 #{request_id} {decision_text}"
            if ok
            else f"申请 #{request_id} 审批失败：{detail}"
        )
        await service.execute_and_log_plan(
            bot,
            group_key=ctx.group_key,
            group_id=ctx.group_id,
            plan=ActionPlan(
                module="join_audit",
                reason="发送按钮审批结果",
                actions=[PlannedAction(action_type=ActionType.SEND_MESSAGE, text=text)],
            ),
            user_id=ctx.user_id,
            event=event,
            event_id=ctx.event_id,
        )
