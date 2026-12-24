from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


def _make_fake_bot(adapter_name: str, self_id: str = "bot1"):
    adapter = SimpleNamespace(get_name=lambda: adapter_name)
    return SimpleNamespace(
        adapter=adapter,
        self_id=self_id,
        call_api=AsyncMock(return_value=None),
        approval_join_request=AsyncMock(return_value=None),
        set_group_members_mute=AsyncMock(return_value=None),
        batch_remove_group_members=AsyncMock(return_value=None),
        post_group_member_blacklist=AsyncMock(return_value=None),
        delete_group_message=AsyncMock(return_value=None),
        put_interaction=AsyncMock(return_value=None),
        send_to_group=AsyncMock(return_value=SimpleNamespace(id="qq-sent-1")),
    )


@pytest.mark.asyncio
async def test_registry_routes_onebot_v11(isolated_service):
    from nonebot_plugin_group_management.adapters import create_default_registry
    from nonebot_plugin_group_management.storage.schemas import (
        ActionPlan,
        ActionType,
        PlannedAction,
    )

    registry = create_default_registry()
    bot = _make_fake_bot("OneBot V11")
    plan = ActionPlan(
        module="test",
        actions=[
            PlannedAction(
                action_type=ActionType.APPROVE_JOIN,
                target_user_id="123",
                request_token="flag-xyz",
                sub_type="add",
            ),
            PlannedAction(
                action_type=ActionType.MUTE,
                target_user_id="123",
                duration_sec=300,
            ),
            PlannedAction(
                action_type=ActionType.KICK,
                target_user_id="123",
                reject_future=False,
            ),
            PlannedAction(
                action_type=ActionType.DELETE_MESSAGE,
                message_id="999",
            ),
        ],
    )
    results = await registry.execute_plan(bot, "888888", plan)  # type: ignore[arg-type]
    assert all(r.success for r in results)
    called_apis = [call.args[0] for call in bot.call_api.await_args_list]
    assert called_apis == [
        "set_group_add_request",
        "set_group_ban",
        "set_group_kick",
        "delete_msg",
    ]


@pytest.mark.asyncio
async def test_registry_routes_qq_official(isolated_service):
    from nonebot_plugin_group_management.adapters import create_default_registry
    from nonebot_plugin_group_management.storage.schemas import (
        ActionPlan,
        ActionType,
        PlannedAction,
    )

    registry = create_default_registry()
    bot = _make_fake_bot("QQ")
    plan = ActionPlan(
        module="test",
        actions=[
            PlannedAction(
                action_type=ActionType.REJECT_JOIN,
                target_user_id="USER_OPENID",
                request_token="jr-1",
                reason="no ads",
                reject_future=True,
            ),
            PlannedAction(
                action_type=ActionType.MUTE,
                target_user_id="USER_OPENID",
                duration_sec=600,
            ),
            PlannedAction(
                action_type=ActionType.BAN,
                target_user_id="USER_OPENID",
                reason="spam",
            ),
            PlannedAction(
                action_type=ActionType.DELETE_MESSAGE,
                message_id="msg-abc",
            ),
            PlannedAction(
                action_type=ActionType.SEND_MESSAGE,
                text="hello qq",
            ),
        ],
    )
    results = await registry.execute_plan(
        bot,  # type: ignore[arg-type]
        "GROUP_OPENID",
        plan,
        event_id="evt-1",
    )
    assert all(r.success for r in results)
    bot.approval_join_request.assert_awaited_once()
    bot.set_group_members_mute.assert_awaited_once()
    bot.batch_remove_group_members.assert_awaited_once()
    bot.post_group_member_blacklist.assert_awaited_once()
    bot.delete_group_message.assert_awaited_once()
    bot.send_to_group.assert_awaited_once_with(
        group_openid="GROUP_OPENID", message="hello qq", event_id="evt-1"
    )


@pytest.mark.asyncio
async def test_registry_generic_fallback_degrades_gracefully(isolated_service):
    from nonebot_plugin_group_management.adapters import create_default_registry
    from nonebot_plugin_group_management.storage.schemas import (
        ActionPlan,
        ActionType,
        PlannedAction,
    )

    registry = create_default_registry()
    bot = _make_fake_bot("UnknownPlatform")
    plan = ActionPlan(
        module="test",
        actions=[
            PlannedAction(
                action_type=ActionType.MUTE, target_user_id="u1", duration_sec=60
            ),
            PlannedAction(action_type=ActionType.KICK, target_user_id="u1"),
            PlannedAction(action_type=ActionType.BAN, target_user_id="u1"),
        ],
    )
    results = await registry.execute_plan(bot, "g1", plan)  # type: ignore[arg-type]
    assert all((not r.supported) and r.degraded for r in results)
