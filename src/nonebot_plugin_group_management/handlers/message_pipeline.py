from nonebot import on_message
from nonebot.matcher import Matcher
from nonebot.adapters import Bot, Event

from ..context import extract_context
from ..services import get_service
from ..storage.schemas import ActionPlan, ActionType, VerifyStatus, PlannedAction


def _is_gm_command(text: str) -> bool:
    stripped = text.strip().lstrip("/")
    return stripped == "gm" or stripped.startswith("gm ")


verify_intercept = on_message(priority=5, block=False)


@verify_intercept.handle()
async def handle_verification_answer(bot: Bot, event: Event, matcher: Matcher) -> None:
    ctx = await extract_context(bot, event)
    if ctx is None or ctx.user_id == ctx.bot_self_id:
        return
    if _is_gm_command(ctx.plain_text):
        return

    service = get_service()
    active = await service.repo.get_active_verification(ctx.group_key, ctx.user_id)
    if active is None:
        return

    settings = await service.repo.get_group_settings(ctx.group_key)
    outcome = await service.verification.submit_answer(
        ctx.group_key,
        ctx.user_id,
        ctx.plain_text,
        settings,
        message_id=ctx.message_id,
        username=ctx.user_name,
    )
    if outcome is None:
        return

    await service.execute_and_log_plan(
        bot,
        group_key=ctx.group_key,
        group_id=ctx.group_id,
        plan=outcome.plan,
        user_id=ctx.user_id,
        event=event,
        event_id=ctx.event_id,
        msg_id=ctx.message_id,
    )
    if outcome.status == VerifyStatus.PASSED and outcome.should_welcome:
        if settings.welcome.enabled and settings.welcome.wait_for_verify:
            await service.trigger_welcome(
                bot,
                group_key=ctx.group_key,
                group_id=ctx.group_id,
                group_name=ctx.group_name,
                user_id=ctx.user_id,
                user_name=ctx.user_name,
                event=event,
                event_id=ctx.event_id,
                msg_id=ctx.message_id,
            )
    matcher.stop_propagation()


moderation_pipeline = on_message(priority=10, block=False)


@moderation_pipeline.handle()
async def handle_moderation(bot: Bot, event: Event, matcher: Matcher) -> None:
    ctx = await extract_context(bot, event)
    if ctx is None or ctx.user_id == ctx.bot_self_id:
        return
    if _is_gm_command(ctx.plain_text):
        return

    service = get_service()
    _, settings = await service.repo.get_or_create_group(
        group_key=ctx.group_key,
        adapter=ctx.adapter_name,
        group_id=ctx.group_id,
        group_name=ctx.group_name,
    )

    violation = None
    if not (ctx.is_admin and settings.banned_words.exempt_admins):
        violation = await service.banned_words.check(
            ctx.group_key, ctx.plain_text, settings
        )

    if violation is None and not (ctx.is_admin and settings.anti_spam.exempt_admins):
        violation = service.anti_spam.check(
            ctx.group_key,
            ctx.user_id,
            ctx.plain_text,
            ctx.mention_count,
            settings,
        )

    if (
        violation is None
        and settings.ai.enabled
        and settings.ai.message_audit_enabled
        and not (ctx.is_admin and settings.ai.exempt_admins)
        and len(ctx.plain_text.strip()) >= settings.ai.min_message_length
    ):
        violation = await service.ai_audit.audit_message(ctx, settings)

    if violation is None:
        return

    plan = await service.punishment.evaluate_punishment(
        group_key=ctx.group_key,
        user_id=ctx.user_id,
        user_name=ctx.user_name,
        source=violation.source,
        reason=violation.reason,
        action=violation.action,
        settings=settings,
        message_id=ctx.message_id,
        delete_message=violation.delete_message,
        mute_duration_sec=violation.mute_duration_sec,
        operator_id="system",
    )
    await service.execute_and_log_plan(
        bot,
        group_key=ctx.group_key,
        group_id=ctx.group_id,
        plan=plan,
        user_id=ctx.user_id,
        event=event,
        event_id=ctx.event_id,
        msg_id=ctx.message_id,
    )
    matcher.stop_propagation()


autoreply_pipeline = on_message(priority=20, block=False)


@autoreply_pipeline.handle()
async def handle_auto_reply(bot: Bot, event: Event) -> None:
    ctx = await extract_context(bot, event)
    if ctx is None or ctx.user_id == ctx.bot_self_id:
        return
    if _is_gm_command(ctx.plain_text):
        return

    service = get_service()
    matched = await service.auto_reply.match(
        ctx.group_key,
        ctx.plain_text,
        user_name=ctx.user_name,
        user_id=ctx.user_id,
        group_name=ctx.group_name,
        group_id=ctx.group_id,
    )
    if matched is None:
        return

    actions: list[PlannedAction] = []
    if matched.delete_trigger and ctx.message_id:
        actions.append(
            PlannedAction(
                action_type=ActionType.DELETE_MESSAGE,
                target_user_id=ctx.user_id,
                message_id=ctx.message_id,
            )
        )
    actions.append(
        PlannedAction(
            action_type=ActionType.SEND_MESSAGE,
            target_user_id=ctx.user_id,
            text=matched.reply_text,
            auto_delete_sec=matched.auto_delete_sec,
        )
    )
    plan = ActionPlan(
        module="auto_reply",
        reason=f"命中自动回复「{matched.rule_name}」",
        actions=actions,
    )
    await service.execute_and_log_plan(
        bot,
        group_key=ctx.group_key,
        group_id=ctx.group_id,
        plan=plan,
        user_id=ctx.user_id,
        event=event,
        event_id=ctx.event_id,
        msg_id=ctx.message_id,
    )
