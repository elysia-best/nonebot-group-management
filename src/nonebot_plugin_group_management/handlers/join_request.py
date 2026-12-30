from nonebot import logger, on_notice, on_request
from nonebot.adapters import Bot, Event

from ..context import (
    resolve_user_profile,
    resolve_qq_group_name,
    resolve_qq_member_info,
    cache_qq_member_username,
)
from ..services import get_service
from ..adapters.base import NormalizedJoinRequest
from ..storage.schemas import ActionPlan, ActionType, PlannedAction
from ..adapters.onebot_v11 import normalize_onebot_v11_join_request
from ..adapters.qq_official import normalize_qq_join_request


async def process_normalized_join_request(
    bot: Bot, req: NormalizedJoinRequest, raw_event: Event | None = None
) -> None:
    service = get_service()
    group_name = ""
    if req.adapter_name == "QQ":
        group_name = await resolve_qq_group_name(bot, req.group_id)
        if not req.username or req.username == req.user_id:
            meta = await resolve_qq_member_info(bot, req.group_id, req.user_id)
            if meta.username:
                req = req.model_copy(update={"username": meta.username})
        if req.username and req.username != req.user_id:
            cache_qq_member_username(
                req.bot_self_id, req.group_id, req.user_id, req.username
            )
    elif req.adapter_name == "OneBot V11":
        profile = await resolve_user_profile(bot, req.user_id)
        updates: dict[str, object] = {}
        if profile.nickname and (not req.username or req.username == req.user_id):
            updates["username"] = profile.nickname
        if req.user_level is None and profile.level is not None:
            updates["user_level"] = profile.level
        if not req.user_bio and profile.bio:
            updates["user_bio"] = profile.bio
        if updates:
            req = req.model_copy(update=updates)
    _, settings = await service.repo.get_or_create_group(
        group_key=req.group_key,
        adapter=req.adapter_name,
        group_id=req.group_id,
        group_name=group_name,
    )
    decision = await service.join_audit.evaluate_request(req, settings)

    if decision.decision == "auto_approved":
        logger.info(f"[{req.group_key}] 用户 {req.user_id} 已由平台自动策略通过")
        return

    if decision.decision == "approve":
        plan = ActionPlan(
            module="join_audit",
            reason="自动通过入群申请",
            actions=[
                PlannedAction(
                    action_type=ActionType.APPROVE_JOIN,
                    target_user_id=req.user_id,
                    request_token=req.request_token,
                    sub_type=req.sub_type,
                )
            ],
        )
        await service.execute_and_log_plan(
            bot,
            group_key=req.group_key,
            group_id=req.group_id,
            plan=plan,
            user_id=req.user_id,
            event=raw_event,
            event_id=None if req.adapter_name == "QQ" else req.event_id,
        )
        return

    if decision.decision == "reject":
        plan = ActionPlan(
            module="join_audit",
            reason=f"自动拒绝入群申请（风控分 {decision.risk_score}）",
            actions=[
                PlannedAction(
                    action_type=ActionType.REJECT_JOIN,
                    target_user_id=req.user_id,
                    request_token=req.request_token,
                    sub_type=req.sub_type,
                    reason=decision.reject_reason,
                    reject_future=decision.add_blacklist,
                )
            ],
        )
        await service.execute_and_log_plan(
            bot,
            group_key=req.group_key,
            group_id=req.group_id,
            plan=plan,
            user_id=req.user_id,
            event=raw_event,
            event_id=None if req.adapter_name == "QQ" else req.event_id,
        )
        return

    # 人工/Web 审批兜底
    await service.repo.add_audit_log(
        group_key=req.group_key,
        adapter=req.adapter_name,
        module="join_audit",
        action="manual_pending",
        user_id=req.user_id,
        operator_id="system",
        detail={
            "request_id": decision.request_id,
            "risk_score": decision.risk_score,
            "risk_reasons": decision.risk_reasons,
        },
    )
    if settings.join_audit.notify_group_on_manual:
        reasons = "；".join(decision.risk_reasons) or "需要管理员确认"
        user_display = (
            f"{req.username} ({req.user_id})"
            if req.username and req.username != req.user_id
            else req.user_id
        )
        notice_text = (
            f"【待审批入群申请 #{decision.request_id}】\n"
            f"用户：{user_display}\n"
            f"附言：{req.comment or '（无）'}\n"
            f"风控分：{decision.risk_score}（{reasons}）"
        )
        plan = ActionPlan(
            module="join_audit",
            reason="发送待审批提醒",
            actions=[
                PlannedAction(
                    action_type=ActionType.SEND_MESSAGE,
                    target_user_id=req.user_id,
                    text=notice_text,
                    metadata={"approval_request_id": decision.request_id},
                )
            ],
        )
        await service.execute_and_log_plan(
            bot,
            group_key=req.group_key,
            group_id=req.group_id,
            plan=plan,
            user_id=req.user_id,
            event=raw_event,
            event_id=None if req.adapter_name == "QQ" else req.event_id,
        )


ob11_join_request = on_request(priority=5, block=False)


@ob11_join_request.handle()
async def handle_ob11_join_request(bot: Bot, event: Event) -> None:
    if bot.adapter.get_name() != "OneBot V11":
        return
    if getattr(event, "request_type", "") != "group":
        return
    req = normalize_onebot_v11_join_request(bot, event)
    await process_normalized_join_request(bot, req, raw_event=event)


qq_join_request = on_notice(priority=5, block=False)


@qq_join_request.handle()
async def handle_qq_join_request(bot: Bot, event: Event) -> None:
    if bot.adapter.get_name() != "QQ":
        return
    if event.get_event_name() != "GROUP_JOIN_REQUEST":
        return
    req = normalize_qq_join_request(bot, event)
    await process_normalized_join_request(bot, req, raw_event=event)
