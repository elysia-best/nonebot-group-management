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

    # 验证卡片应使用 msg_type=2 + markdown + keyboard，同时 @ 用户与显示昵称、群名
    qq_bot.post_group_messages.assert_awaited_once()
    verify_kwargs = qq_bot.post_group_messages.await_args.kwargs
    assert verify_kwargs["msg_type"] == 2
    assert "content" not in verify_kwargs
    assert verify_kwargs.get("keyboard") is not None
    verify_content = verify_kwargs["markdown"].content
    assert verify_kwargs.get("event_id") == "evt-add-001"
    assert "msg_id" not in verify_kwargs
    assert "<@USER_OPENID_1>" in verify_content
    assert "小明" in verify_content
    assert "星尘交流群" in verify_content
    assert "GROUP_OPENID_1" not in verify_content

    row = await svc.repo.get_active_verification(group_key, "USER_OPENID_1")
    assert row is not None
    assert row.username == "小明"
    assert row.button_token is not None

    # 群配置表中也应记录真实群名称
    group_row, _ = await svc.repo.get_or_create_group(group_key)
    assert group_row.group_name == "星尘交流群"

    # 点击验证按钮通过后，验证通过提示与欢迎语均正确显示（含 @ 时走 msg_type=2）
    qq_bot.post_group_messages.reset_mock()
    inter_event = fake_qq_interaction_event(f"gm_verify:{row.button_token}")
    await handle_qq_interaction(qq_bot, inter_event)  # type: ignore[arg-type]

    sent_texts = [
        call.kwargs["message"] for call in qq_bot.send_to_group.await_args_list
    ]
    md_texts = [
        call.kwargs["markdown"].content
        for call in qq_bot.post_group_messages.await_args_list
    ]
    assert all(
        call.kwargs.get("event_id") == "evt-inter-001" and "msg_id" not in call.kwargs
        for call in qq_bot.send_to_group.await_args_list
    )
    assert all(
        call.kwargs.get("event_id") == "evt-inter-001"
        and call.kwargs.get("msg_type") == 2
        and "msg_id" not in call.kwargs
        for call in qq_bot.post_group_messages.await_args_list
    )
    assert any("小明" in text and "验证通过" in text for text in sent_texts)
    assert any("<@USER_OPENID_1>" in text and "星尘交流群" in text for text in md_texts)
    assert all("GROUP_OPENID_1" not in text for text in sent_texts + md_texts)


@pytest.mark.asyncio
async def test_qq_verification_without_member_api_uses_at_and_join_request_name(
    isolated_service,
):
    from nonebot_plugin_group_management.storage.schemas import (
        VerifyMode,
        GroupSettings,
        JoinAuditMode,
    )
    from nonebot_plugin_group_management.adapters.qq_official import (
        normalize_qq_join_request,
    )
    from nonebot_plugin_group_management.handlers.join_request import (
        process_normalized_join_request,
    )
    from nonebot_plugin_group_management.handlers.member_change import (
        handle_member_joined,
    )

    svc = isolated_service
    group_key = "QQ:GROUP_OPENID_1"
    settings = GroupSettings()
    settings.join_audit.enabled = True
    settings.join_audit.mode = JoinAuditMode.MANUAL
    settings.join_audit.notify_group_on_manual = False
    settings.verification.enabled = True
    settings.verification.mode = VerifyMode.BUTTON
    settings.verification.mute_before_verify = False
    # 模拟旧版模板中仍使用 {user_name}
    settings.verification.prompt_template = (
        "欢迎 {user_name}！请在 {timeout} 秒内完成验证：{question}"
    )
    await svc.repo.update_group_settings(group_key, settings)

    qq_bot = SimpleNamespace(
        adapter=SimpleNamespace(get_name=lambda: QQAdapter.get_name()),
        self_id="qq_bot_2",
        get_group_info=AsyncMock(
            return_value=SimpleNamespace(
                group_openid="GROUP_OPENID_1", group_name="测试群"
            )
        ),
        # 模拟机器人无 get_group_member 权限（11253）
        get_group_member=AsyncMock(side_effect=RuntimeError("11253 permission denied")),
        # 模拟无 Markdown/Keyboard 权限，自动降级为文本口令验证
        post_group_messages=AsyncMock(
            side_effect=RuntimeError("50056 markdown/keyboard not permitted")
        ),
        send_to_group=AsyncMock(return_value=SimpleNamespace(id="qq-fallback-1")),
    )

    # 1. 有入群申请（username="小蓝"），get_group_member 失败时仍应保留昵称并 @ 用户
    jr_event = fake_qq_join_request_event(member_openid="OPENID_A", username="小蓝")
    req = normalize_qq_join_request(qq_bot, jr_event)  # type: ignore[arg-type]
    await process_normalized_join_request(qq_bot, req, raw_event=jr_event)  # type: ignore[arg-type]

    add_a = fake_qq_member_add_event(member_openid="OPENID_A", event_id="evt-a")
    await handle_member_joined(qq_bot, add_a)  # type: ignore[arg-type]

    msg_a = qq_bot.send_to_group.await_args.kwargs["message"]
    assert "小蓝" in msg_a
    assert "OPENID_A" not in msg_a
    assert "请发送验证口令" in msg_a

    # 2. 无入群申请、无成员权限且无 Markdown 权限时，纯文本降级不应泄露裸 openid
    qq_bot.send_to_group.reset_mock()
    add_b = fake_qq_member_add_event(member_openid="OPENID_B", event_id="evt-b")
    await handle_member_joined(qq_bot, add_b)  # type: ignore[arg-type]

    msg_b = qq_bot.send_to_group.await_args.kwargs["message"]
    assert msg_b.startswith("欢迎 新成员！")
    assert "OPENID_B" not in msg_b


@pytest.mark.asyncio
async def test_qq_interaction_acks_before_slow_api_calls(isolated_service):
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
    await svc.repo.update_group_settings(group_key, settings)

    call_order: list[str] = []

    async def _put_interaction(**kwargs):
        call_order.append("put_interaction")

    async def _get_group_info(**kwargs):
        call_order.append("get_group_info")
        raise RuntimeError("timeout")

    async def _get_group_member(**kwargs):
        call_order.append("get_group_member")
        raise RuntimeError("11253")

    qq_bot = SimpleNamespace(
        adapter=SimpleNamespace(get_name=lambda: QQAdapter.get_name()),
        self_id="qq_bot_3",
        get_group_info=AsyncMock(side_effect=_get_group_info),
        get_group_member=AsyncMock(side_effect=_get_group_member),
        post_group_messages=AsyncMock(return_value=SimpleNamespace(id="qq-card-3")),
        send_to_group=AsyncMock(return_value=SimpleNamespace(id="qq-msg-3")),
        set_group_members_mute=AsyncMock(return_value=None),
        delete_group_message=AsyncMock(return_value=None),
        put_interaction=AsyncMock(side_effect=_put_interaction),
    )

    await handle_member_joined(qq_bot, fake_qq_member_add_event())  # type: ignore[arg-type]
    row = await svc.repo.get_active_verification(group_key, "USER_OPENID_1")
    assert row is not None
    assert row.button_token is not None

    call_order.clear()
    inter_event = fake_qq_interaction_event(f"gm_verify:{row.button_token}")
    await handle_qq_interaction(qq_bot, inter_event)  # type: ignore[arg-type]

    # 必须在任何外部 HTTP 查询之前完成 put_interaction ACK（满足 QQ 3 秒限制）
    assert call_order[0] == "put_interaction"
    qq_bot.put_interaction.assert_awaited_once_with(interaction_id="inter-001", code=0)
    # 无昵称时按钮验证通过提示包含 @，走 msg_type=2 Markdown 让 QQ 解析为真实昵称
    assert qq_bot.post_group_messages.await_count == 2
    pass_kwargs = qq_bot.post_group_messages.await_args_list[1].kwargs
    assert pass_kwargs["msg_type"] == 2
    assert pass_kwargs["markdown"].content == "<@USER_OPENID_1> 按钮验证通过！"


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
    notice_kwargs = qq_bot.send_to_group.await_args.kwargs
    assert "小红" in notice_kwargs["message"]
    assert "/gm audit approve " in notice_kwargs["message"]
    assert "/gm audit reject " in notice_kwargs["message"]
    assert "event_id" not in notice_kwargs
    assert "msg_id" not in notice_kwargs

    # 即使未传入 raw_event，也不应附带 GROUP_JOIN_REQUEST 的 event_id
    qq_bot.send_to_group.reset_mock()
    await process_normalized_join_request(qq_bot, req, raw_event=None)  # type: ignore[arg-type]
    notice_kwargs_no_raw = qq_bot.send_to_group.await_args.kwargs
    assert "event_id" not in notice_kwargs_no_raw
    assert "msg_id" not in notice_kwargs_no_raw


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("decision", "platform_op", "status"),
    [("approve", "approve", "approved"), ("reject", "decline", "rejected")],
)
async def test_qq_join_approval_buttons(
    isolated_service, decision, platform_op, status
):
    from nonebot_plugin_group_management.storage.schemas import (
        GroupSettings,
        JoinAuditMode,
    )
    from nonebot_plugin_group_management.adapters.qq_official import (
        normalize_qq_join_request,
    )
    from nonebot_plugin_group_management.handlers.interaction import (
        handle_qq_interaction,
    )
    from nonebot_plugin_group_management.handlers.join_request import (
        process_normalized_join_request,
    )

    settings = GroupSettings()
    settings.join_audit.enabled = True
    settings.join_audit.mode = JoinAuditMode.MANUAL
    settings.join_audit.notify_group_on_manual = True
    await isolated_service.repo.update_group_settings("QQ:GROUP_OPENID_1", settings)

    async def lookup_member(*, group_openid, member_openid):
        bot.put_interaction.assert_awaited()
        role = "admin" if member_openid == "ADMIN" else "member"
        return SimpleNamespace(member_role=role, username=member_openid)

    bot = SimpleNamespace(
        adapter=SimpleNamespace(get_name=QQAdapter.get_name),
        self_id="qq_approval_bot",
        get_group_member=AsyncMock(side_effect=lookup_member),
        post_group_messages=AsyncMock(return_value=SimpleNamespace(id="approval-card")),
        send_to_group=AsyncMock(return_value=SimpleNamespace(id="approval-result")),
        approval_join_request=AsyncMock(),
        put_interaction=AsyncMock(),
    )
    event = fake_qq_join_request_event(username="申请人")
    request = normalize_qq_join_request(bot, event)  # type: ignore[arg-type]
    await process_normalized_join_request(bot, request, raw_event=event)  # type: ignore[arg-type]

    card = bot.post_group_messages.await_args.kwargs
    assert card["msg_type"] == 2
    assert "event_id" not in card
    assert "/gm audit" not in card["markdown"].content
    bot.send_to_group.assert_not_awaited()
    buttons = card["keyboard"].content.rows[0].buttons
    assert [button.render_data.label for button in buttons] == ["通过", "拒绝"]
    assert all(button.action.type == 1 for button in buttons)
    payloads = {
        button.action.data.split(":")[1]: button.action.data for button in buttons
    }
    payload = payloads[decision]
    request_id = int(payload.split(":")[-1])

    member_click = fake_qq_interaction_event(payload, group_member_openid="MEMBER")
    other_group_click = fake_qq_interaction_event(
        payload, group_openid="OTHER_GROUP", group_member_openid="ADMIN"
    )
    await handle_qq_interaction(bot, member_click)  # type: ignore[arg-type]
    await handle_qq_interaction(bot, other_group_click)  # type: ignore[arg-type]
    bot.approval_join_request.assert_not_awaited()
    bot.put_interaction.reset_mock()

    admin_click = fake_qq_interaction_event(payload, group_member_openid="ADMIN")
    other_decision = "reject" if decision == "approve" else "approve"
    duplicate_click = fake_qq_interaction_event(
        payloads[other_decision], id="duplicate", group_member_openid="ADMIN"
    )
    await handle_qq_interaction(bot, admin_click)  # type: ignore[arg-type]
    await handle_qq_interaction(bot, duplicate_click)  # type: ignore[arg-type]
    assert bot.approval_join_request.await_count == 1
    assert bot.approval_join_request.await_args.kwargs["op"] == platform_op
    row = await isolated_service.repo.get_join_request(request_id)
    assert row is not None
    assert row.status == status
    assert row.decided_by == "ADMIN"
    assert any(
        "无法重复审批" in call.kwargs["message"]
        for call in bot.send_to_group.await_args_list
    )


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
