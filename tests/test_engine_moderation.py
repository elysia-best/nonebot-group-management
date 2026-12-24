import pytest


@pytest.mark.asyncio
async def test_banned_words_normalization_and_modes(isolated_service):
    from nonebot_plugin_group_management.storage.schemas import (
        PunishAction,
        GroupSettings,
    )
    from nonebot_plugin_group_management.engine.banned_words import normalize_text

    svc = isolated_service
    gk = "OneBot V11:30003"
    settings = GroupSettings()
    await svc.repo.add_banned_word(gk, "加薇", match_mode="fuzzy")
    await svc.repo.add_banned_word(
        gk, r"免费\d+元", match_mode="regex", action_override="mute"
    )
    await svc.repo.add_banned_word("*", "全球违禁词", match_mode="contains")

    assert normalize_text("Ａ\u200bＢ Ｃ", strip_separators=True) == "abc"

    v1 = await svc.banned_words.check(gk, "加\u200b 薇 信聊", settings)
    assert v1 is not None
    assert v1.source == "banned_word"

    v2 = await svc.banned_words.check(gk, "领取免费100元红包", settings)
    assert v2 is not None
    assert v2.action == PunishAction.MUTE

    v3 = await svc.banned_words.check(gk, "这里有全球违禁词啊", settings)
    assert v3 is not None


@pytest.mark.asyncio
async def test_anti_spam_flood_repeat_links_and_new_member(isolated_service):
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    gk = "OneBot V11:40004"
    settings = GroupSettings()
    settings.anti_spam.flood_window_sec = 10
    settings.anti_spam.flood_max_messages = 4
    settings.anti_spam.repeat_max_count = 3
    settings.anti_spam.block_links = True
    settings.anti_spam.link_whitelist = ["github.com"]

    assert (
        svc.anti_spam.check(
            gk, "u1", "看看 https://github.com/nonebot", 0, settings, now=1.0
        )
        is None
    )
    v_link = svc.anti_spam.check(
        gk, "u1", "快点 https://spam.xyz/deal", 0, settings, now=2.0
    )
    assert v_link is not None
    assert v_link.source == "anti_spam"

    assert svc.anti_spam.check(gk, "u2", "大家好啊", 0, settings, now=10.0) is None
    assert svc.anti_spam.check(gk, "u2", "大家好啊", 0, settings, now=11.0) is None
    v_rep = svc.anti_spam.check(gk, "u2", "大家好啊", 0, settings, now=12.0)
    assert v_rep is not None
    assert "重复" in v_rep.reason

    for i in range(4):
        assert (
            svc.anti_spam.check(gk, "u3", f"msg-{i}", 0, settings, now=20.0 + i) is None
        )
    v_flood = svc.anti_spam.check(gk, "u3", "msg-4", 0, settings, now=24.5)
    assert v_flood is not None
    assert "刷屏" in v_flood.reason

    svc.anti_spam.record_member_join(gk, "newbie", now=100.0)
    assert svc.anti_spam.check(gk, "newbie", "a", 0, settings, now=101.0) is None
    assert svc.anti_spam.check(gk, "newbie", "b", 0, settings, now=102.0) is None
    v_new = svc.anti_spam.check(gk, "newbie", "c", 0, settings, now=103.0)
    assert v_new is not None


@pytest.mark.asyncio
async def test_auto_reply_priority_regex_and_cooldown(isolated_service):
    svc = isolated_service
    gk = "OneBot V11:50005"
    await svc.repo.add_auto_reply(
        gk,
        name="低优先包含",
        triggers=["你好"],
        reply_template="你好呀",
        match_mode="contains",
        priority=1,
        cooldown_sec=10,
    )
    await svc.repo.add_auto_reply(
        gk,
        name="高优先正则",
        triggers=[r"查询\s*(\w+)"],
        reply_template="{user_name} 正在查询：{1}",
        match_mode="regex",
        priority=20,
        cooldown_sec=10,
    )

    m1 = await svc.auto_reply.match(
        gk, "你好 查询 ABC", user_name="Tom", user_id="1", now=100.0
    )
    assert m1 is not None
    assert m1.rule_name == "高优先正则"
    assert m1.reply_text == "Tom 正在查询：ABC"

    m2 = await svc.auto_reply.match(gk, "查询 XYZ", now=105.0)
    assert m2 is None

    m3 = await svc.auto_reply.match(gk, "查询 XYZ", now=112.0)
    assert m3 is not None


@pytest.mark.asyncio
async def test_punishment_warning_escalation_and_ban(isolated_service):
    from nonebot_plugin_group_management.storage.schemas import (
        ActionType,
        PunishAction,
        GroupSettings,
        EscalationStep,
    )

    svc = isolated_service
    gk = "OneBot V11:60006"
    settings = GroupSettings()
    settings.punishment.warn_ttl_hours = 72
    settings.punishment.escalation_steps = [
        EscalationStep(count=2, action=PunishAction.MUTE, duration_sec=600),
        EscalationStep(count=3, action=PunishAction.BAN, duration_sec=0),
    ]

    p1 = await svc.punishment.evaluate_punishment(
        group_key=gk,
        user_id="bad_u",
        user_name="BadUser",
        source="banned_word",
        reason="违规1",
        action=PunishAction.WARN,
        settings=settings,
        message_id="m1",
        delete_message=True,
    )
    assert p1.warn_count == 1
    assert not p1.escalated_from_warn
    assert any(a.action_type == ActionType.DELETE_MESSAGE for a in p1.actions)

    p2 = await svc.punishment.evaluate_punishment(
        group_key=gk,
        user_id="bad_u",
        user_name="BadUser",
        source="banned_word",
        reason="违规2",
        action=PunishAction.WARN,
        settings=settings,
    )
    assert p2.warn_count == 2
    assert p2.escalated_from_warn
    assert any(a.action_type == ActionType.MUTE for a in p2.actions)

    p3 = await svc.punishment.evaluate_punishment(
        group_key=gk,
        user_id="bad_u",
        user_name="BadUser",
        source="anti_spam",
        reason="违规3",
        action=PunishAction.WARN,
        settings=settings,
    )
    assert p3.warn_count == 3
    assert any(a.action_type == ActionType.BAN for a in p3.actions)
    assert await svc.repo.is_blacklisted(gk, "bad_u") is True
