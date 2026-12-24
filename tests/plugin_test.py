from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fake import (
    fake_qq_member_add_event,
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
        get_group_member=AsyncMock(
            return_value=SimpleNamespace(member_role="admin", username="QQAdmin")
        ),
    )

    jr_event = fake_qq_join_request_event()
    jr_ctx = await extract_context(qq_bot, jr_event)  # type: ignore[arg-type]
    assert jr_ctx is not None
    assert jr_ctx.group_key == "QQ:GROUP_OPENID_1"
    assert jr_ctx.user_id == "USER_OPENID_1"

    norm_jr = normalize_qq_join_request(qq_bot, jr_event)  # type: ignore[arg-type]
    assert norm_jr.comment == "NoneBot"
    assert norm_jr.group_key == "QQ:GROUP_OPENID_1"

    add_event = fake_qq_member_add_event()
    add_ctx = await extract_context(qq_bot, add_event)  # type: ignore[arg-type]
    assert add_ctx is not None
    assert add_ctx.group_id == "GROUP_OPENID_1"

    msg_event = fake_qq_group_message_event(content="hello qq")
    msg_ctx = await extract_context(qq_bot, msg_event)  # type: ignore[arg-type]
    assert msg_ctx is not None
    assert msg_ctx.role_level == RoleLevel.ADMIN
    assert msg_ctx.is_admin is True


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
