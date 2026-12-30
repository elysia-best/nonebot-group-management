from dataclasses import replace

from nonebot import on_notice
from nonebot.adapters import Bot, Event

from ..context import extract_context, cache_qq_member_username
from ..services import get_service


async def handle_member_joined(bot: Bot, event: Event) -> None:
    ctx = await extract_context(bot, event)
    if ctx is None:
        return
    if ctx.user_id == ctx.bot_self_id:
        return

    service = get_service()
    if ctx.adapter_name == "QQ" and (not ctx.user_name or ctx.user_name == ctx.user_id):
        fallback_name = await service.repo.get_latest_join_request_username(
            ctx.group_key, ctx.user_id
        )
        if fallback_name:
            ctx = replace(ctx, user_name=fallback_name)
            cache_qq_member_username(
                ctx.bot_self_id, ctx.group_id, ctx.user_id, fallback_name
            )
    _, settings = await service.repo.get_or_create_group(
        group_key=ctx.group_key,
        adapter=ctx.adapter_name,
        group_id=ctx.group_id,
        group_name=ctx.group_name,
    )
    service.anti_spam.record_member_join(ctx.group_key, ctx.user_id)

    if settings.verification.enabled:
        executor = service.registry.get_executor(bot)
        row, plan = await service.verification.start_verification(
            group_key=ctx.group_key,
            adapter=ctx.adapter_name,
            bot_self_id=ctx.bot_self_id,
            group_id=ctx.group_id,
            group_name=ctx.group_name,
            user_id=ctx.user_id,
            username=ctx.user_name,
            settings=settings,
            capabilities=executor.capabilities,
        )
        await service.execute_and_log_plan(
            bot,
            group_key=ctx.group_key,
            group_id=ctx.group_id,
            plan=plan,
            user_id=ctx.user_id,
            event=event,
            event_id=ctx.event_id,
            verification_id=row.id,
        )
        if settings.welcome.enabled and not settings.welcome.wait_for_verify:
            await service.trigger_welcome(
                bot,
                group_key=ctx.group_key,
                group_id=ctx.group_id,
                group_name=ctx.group_name,
                user_id=ctx.user_id,
                user_name=ctx.user_name,
                event=event,
                event_id=ctx.event_id,
            )
        return

    if settings.welcome.enabled:
        await service.trigger_welcome(
            bot,
            group_key=ctx.group_key,
            group_id=ctx.group_id,
            group_name=ctx.group_name,
            user_id=ctx.user_id,
            user_name=ctx.user_name,
            event=event,
            event_id=ctx.event_id,
        )


async def handle_member_left(bot: Bot, event: Event) -> None:
    ctx = await extract_context(bot, event)
    if ctx is None:
        return
    service = get_service()
    await service.repo.cancel_user_verifications(ctx.group_key, ctx.user_id)
    service.anti_spam.tracker.clear_user(ctx.group_key, ctx.user_id)


member_change_matcher = on_notice(priority=6, block=False)


@member_change_matcher.handle()
async def on_member_change(bot: Bot, event: Event) -> None:
    adapter = bot.adapter.get_name()
    event_name = event.get_event_name()
    if adapter == "OneBot V11":
        if event_name.startswith("notice.group_increase"):
            await handle_member_joined(bot, event)
        elif event_name.startswith("notice.group_decrease"):
            await handle_member_left(bot, event)
        return

    if adapter == "QQ":
        if event_name == "GROUP_MEMBER_ADD":
            await handle_member_joined(bot, event)
        elif event_name == "GROUP_MEMBER_REMOVE":
            await handle_member_left(bot, event)
