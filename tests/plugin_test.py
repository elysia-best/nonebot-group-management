from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fake import (
    fake_qq_member_add_event,
    fake_qq_interaction_event,
    fake_qq_join_request_event,
    fake_qq_group_message_event,
    fake_group_message_event_v11,
)
from nonebot.adapters.qq import Adapter as QQAdapter
from nonebot.adapters.onebot.v11 import Adapter as OnebotV11Adapter


@pytest.mark.asyncio
async def test_qq_context_fallback_and_role_resolution(isolated_service):
    from nonebot_plugin_group_management.context import RoleLevel, extract_context
    from nonebot_plugin_group_management.adapters.qq_official import (
        normalize_qq_join_request,
    )

    qq_bot = SimpleNamespace(
        adapter=SimpleNamespace(get_name=lambda: QQAdapter.get_name()),
        self_id="qq_bot_1",
        get_group_info=AsyncMock(
            return_value=SimpleNamespace(
                group_openid="GROUP_OPENID_1", group_name="NoneBot 测试群"
            )
        ),
        get_group_member=AsyncMock(
            return_value=SimpleNamespace(member_role="admin", username="QQAdmin")
        ),
    )

    jr_event = fake_qq_join_request_event()
    jr_ctx = await extract_context(qq_bot, jr_event)  # type: ignore[arg-type]
    assert jr_ctx is not None
    assert jr_ctx.group_key == "QQ:GROUP_OPENID_1"
    assert jr_ctx.group_name == "NoneBot 测试群"
    assert jr_ctx.user_id == "USER_OPENID_1"
    assert jr_ctx.user_name == "NewMember"

    norm_jr = normalize_qq_join_request(qq_bot, jr_event)  # type: ignore[arg-type]
    assert norm_jr.comment == "NoneBot"
    assert norm_jr.group_key == "QQ:GROUP_OPENID_1"

    add_event = fake_qq_member_add_event()
    add_ctx = await extract_context(qq_bot, add_event)  # type: ignore[arg-type]
    assert add_ctx is not None
    assert add_ctx.group_id == "GROUP_OPENID_1"
    assert add_ctx.group_name == "NoneBot 测试群"
    assert add_ctx.user_name == "QQAdmin"

    msg_event = fake_qq_group_message_event(content="hello qq")
    msg_ctx = await extract_context(qq_bot, msg_event)  # type: ignore[arg-type]
    assert msg_ctx is not None
    assert msg_ctx.group_name == "NoneBot 测试群"
    assert msg_ctx.user_name == "QQAdmin"
    assert msg_ctx.role_level == RoleLevel.ADMIN
    assert msg_ctx.is_admin is True

    # 群信息与成员信息均应命中 TTL 缓存，不重复调用 QQ API
    qq_bot.get_group_info.assert_awaited_once_with(group_id="GROUP_OPENID_1")
    qq_bot.get_group_member.assert_awaited_once_with(
        group_openid="GROUP_OPENID_1", member_openid="USER_OPENID_1"
    )


@pytest.mark.asyncio
async def test_qq_member_join_verification_and_welcome_display_names(isolated_service):
    from nonebot_plugin_group_management.storage.schemas import (
        VerifyMode,
        GroupSettings,
    )
    from nonebot_plugin_group_management.handlers.interaction import (
        handle_qq_interaction,
    )
    from nonebot_plugin_group_management.handlers.member_change import (
        handle_member_joined,
    )

    svc = isolated_service
    group_key = "QQ:GROUP_OPENID_1"
    settings = GroupSettings()
    settings.verification.enabled = True
    settings.verification.mode = VerifyMode.BUTTON
    settings.verification.mute_before_verify = False
    settings.verification.prompt_template = (
        "欢迎 {user_name} 加入 {group_name}！请完成验证：{question}"
    )
    settings.welcome.enabled = True
    settings.welcome.wait_for_verify = True
    settings.welcome.template = "欢迎 {at} 加入 {group_name}！"
    await svc.repo.update_group_settings(group_key, settings)

    qq_bot = SimpleNamespace(
        adapter=SimpleNamespace(get_name=lambda: QQAdapter.get_name()),
        self_id="qq_bot_1",
        get_group_info=AsyncMock(
            return_value=SimpleNamespace(
                group_openid="GROUP_OPENID_1", group_name="星尘交流群"
            )
        ),
        get_group_member=AsyncMock(
            return_value=SimpleNamespace(member_role="member", username="小明")
        ),
        post_group_messages=AsyncMock(return_value=SimpleNamespace(id="qq-card-1")),
        send_to_group=AsyncMock(return_value=SimpleNamespace(id="qq-msg-2")),
        set_group_members_mute=AsyncMock(return_value=None),
        delete_group_message=AsyncMock(return_value=None),
        put_interaction=AsyncMock(return_value=None),
    )

    add_event = fake_qq_member_add_event()
    await handle_member_joined(qq_bot, add_event)  # type: ignore[arg-type]

    # 验证卡片应显示昵称与群名，而不是 openid
    qq_bot.post_group_messages.assert_awaited_once()
    verify_content = qq_bot.post_group_messages.await_args.kwargs["content"]
    assert "小明" in verify_content
    assert "星尘交流群" in verify_content
    assert "USER_OPENID_1" not in verify_content
    assert "GROUP_OPENID_1" not in verify_content

    row = await svc.repo.get_active_verification(group_key, "USER_OPENID_1")
    assert row is not None
    assert row.username == "小明"
    assert row.button_token is not None

    # 群配置表中也应记录真实群名称
    group_row, _ = await svc.repo.get_or_create_group(group_key)
    assert group_row.group_name == "星尘交流群"

    # 点击验证按钮通过后，验证通过提示与欢迎语都应显示昵称与群名
    inter_event = fake_qq_interaction_event(f"gm_verify:{row.button_token}")
    await handle_qq_interaction(qq_bot, inter_event)  # type: ignore[arg-type]

    sent_texts = [
        call.kwargs["message"] for call in qq_bot.send_to_group.await_args_list
    ]
    assert any("小明" in text and "验证通过" in text for text in sent_texts)
    assert any("@小明" in text and "星尘交流群" in text for text in sent_texts)
    assert all("USER_OPENID_1" not in text for text in sent_texts)
    assert all("GROUP_OPENID_1" not in text for text in sent_texts)


@pytest.mark.asyncio
async def test_qq_join_request_resolves_group_name_and_username(isolated_service):
    from nonebot_plugin_group_management.storage.schemas import (
        GroupSettings,
        JoinAuditMode,
    )
    from nonebot_plugin_group_management.adapters.qq_official import (
        normalize_qq_join_request,
    )
    from nonebot_plugin_group_management.handlers.join_request import (
        process_normalized_join_request,
    )

    svc = isolated_service
    group_key = "QQ:GROUP_OPENID_1"
    settings = GroupSettings()
    settings.join_audit.enabled = True
    settings.join_audit.mode = JoinAuditMode.MANUAL
    settings.join_audit.notify_group_on_manual = True
    await svc.repo.update_group_settings(group_key, settings)

    qq_bot = SimpleNamespace(
        adapter=SimpleNamespace(get_name=lambda: QQAdapter.get_name()),
        self_id="qq_bot_1",
        get_group_info=AsyncMock(
            return_value=SimpleNamespace(
                group_openid="GROUP_OPENID_1", group_name="开发讨论群"
            )
        ),
        get_group_member=AsyncMock(
            return_value=SimpleNamespace(member_role="member", username="小红")
        ),
        send_to_group=AsyncMock(return_value=SimpleNamespace(id="qq-notice-1")),
    )

    jr_event = fake_qq_join_request_event(username="")
    req = normalize_qq_join_request(qq_bot, jr_event)  # type: ignore[arg-type]
    await process_normalized_join_request(qq_bot, req, raw_event=jr_event)  # type: ignore[arg-type]

    group_row, _ = await svc.repo.get_or_create_group(group_key)
    assert group_row.group_name == "开发讨论群"
    notice_text = qq_bot.send_to_group.await_args.kwargs["message"]
    assert "小红" in notice_text


@pytest.mark.asyncio
async def test_welcome_render_safe_and_at(isolated_service):
    from nonebot_plugin_group_management.engine.welcome import render_welcome_message

    msg = render_welcome_message(
        "欢迎 {at}（{user_name}）加入 {group_name}！{unknown}",
        user_id="12345",
        user_name="Alice",
        group_id="999",
        group_name="测试群",
    )
    plain = msg.extract_plain_text()
    assert "Alice" in plain
    assert "测试群" in plain
    assert "{unknown}" in plain
    assert any(seg.type == "at" for seg in msg)


@pytest.mark.asyncio
async def test_ob11_context_fallback(isolated_service):
    from nonebot_plugin_group_management.context import extract_context

    ob_bot = SimpleNamespace(
        adapter=SimpleNamespace(get_name=lambda: OnebotV11Adapter.get_name()),
        self_id="1",
    )
    ev = fake_group_message_event_v11(group_id=1234, user_id=5678)
    ctx = await extract_context(ob_bot, ev)  # type: ignore[arg-type]
    assert ctx is not None
    assert ctx.group_key == "OneBot V11:1234"
    assert ctx.user_id == "5678"
