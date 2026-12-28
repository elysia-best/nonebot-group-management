from nonebot import on_notice
from nonebot.adapters import Bot, Event

from ..context import extract_context
from ..services import get_service

interaction_matcher = on_notice(priority=4, block=False)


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

    service = get_service()
    executor = service.registry.get_executor(bot)
    ctx = await extract_context(bot, event)
    if ctx is None:
        return

    if button_data.startswith("gm_verify:"):
        token = button_data.removeprefix("gm_verify:")
        outcome = await service.verification.submit_button_token(
            token, ctx.user_id, username=ctx.user_name
        )
        if outcome is None:
            await executor.ack_interaction(bot, interaction_id=interaction_id, code=1)
            return
        await executor.ack_interaction(bot, interaction_id=interaction_id, code=0)
        await service.execute_and_log_plan(
            bot,
            group_key=outcome.group_key,
            group_id=outcome.group_id,
            plan=outcome.plan,
            user_id=outcome.user_id,
            event=event,
            event_id=ctx.event_id,
        )
        if outcome.should_welcome:
            settings = await service.repo.get_group_settings(outcome.group_key)
            if settings.welcome.enabled and settings.welcome.wait_for_verify:
                await service.trigger_welcome(
                    bot,
                    group_key=outcome.group_key,
                    group_id=outcome.group_id,
                    group_name=ctx.group_name,
                    user_id=outcome.user_id,
                    user_name=outcome.username or ctx.user_name,
                    event=event,
                    event_id=ctx.event_id,
                )
        return

    if button_data.startswith(("gm_audit:approve:", "gm_audit:reject:")):
        if not ctx.is_admin:
            await executor.ack_interaction(bot, interaction_id=interaction_id, code=1)
            return
        parts = button_data.split(":")
        if len(parts) != 3 or not parts[2].isdigit():
            await executor.ack_interaction(bot, interaction_id=interaction_id, code=1)
            return
        approve = parts[1] == "approve"
        req_id = int(parts[2])
        ok, _, _ = await service.decide_join_request_by_id(
            req_id,
            approve=approve,
            operator_id=ctx.user_id,
            bot=bot,
        )
        await executor.ack_interaction(
            bot, interaction_id=interaction_id, code=0 if ok else 1
        )
