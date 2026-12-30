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
@pytest.mark.parametrize(
    ("code", "falls_back"), [(50056, True), (304057, True), (123, False), (None, True)]
)
async def test_qq_approval_notice_fallback_only_when_unsupported(
    isolated_service, code, falls_back
):
    from nonebot.drivers import Response
    from nonebot.adapters.qq.exception import ActionFailed

    from nonebot_plugin_group_management.storage.schemas import (
        ActionType,
        PlannedAction,
    )

    bot = _make_fake_bot("QQ")
    error = ActionFailed(Response(400, content=f'{{"code": {code}}}'))
    bot.post_group_messages = AsyncMock(side_effect=error)
    if code is None:
        bot.bot_info = SimpleNamespace(
            use_websocket=True, intent=SimpleNamespace(interaction=False)
        )
    result = await isolated_service.registry.execute_action(
        bot,
        "group1",
        PlannedAction(
            action_type=ActionType.SEND_MESSAGE,
            text="待审批入群申请",
            metadata={"approval_request_id": 42},
        ),
    )
    if code is None:
        bot.post_group_messages.assert_not_awaited()
    else:
        bot.post_group_messages.assert_awaited_once()
    assert result.success is falls_back
    if falls_back:
        bot.send_to_group.assert_awaited_once()
        text = bot.send_to_group.await_args.kwargs["message"]
        assert "/gm audit approve 42" in text
        assert "/gm audit reject 42" in text
    else:
        bot.send_to_group.assert_not_awaited()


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


@pytest.mark.asyncio
async def test_qq_official_reply_id_resolution_and_40034027_fallback(isolated_service):
    from fake import (
        fake_qq_member_add_event,
        fake_qq_interaction_event,
        fake_qq_join_request_event,
        fake_qq_group_message_event,
    )

    from nonebot_plugin_group_management.adapters.qq_official import QQOfficialExecutor

    executor = QQOfficialExecutor()
    bot = _make_fake_bot("QQ")

    # 1. GROUP_JOIN_REQUEST 不支持 event_id 被动回复，应直接走主动消息（不传 event_id）
    jr_event = fake_qq_join_request_event()
    res_jr = await executor.send_group_message(
        bot,  # type: ignore[arg-type]
        group_id="G1",
        message="待审批提醒",
        reply_event=jr_event,
        event_id=jr_event.event_id,
    )
    assert res_jr.success is True
    bot.send_to_group.assert_awaited_with(group_openid="G1", message="待审批提醒")

    # 2. GROUP_MEMBER_ADD 使用 event_id
    bot.send_to_group.reset_mock()
    add_event = fake_qq_member_add_event()
    res_add = await executor.send_group_message(
        bot,  # type: ignore[arg-type]
        group_id="G1",
        message="欢迎入群",
        reply_event=add_event,
    )
    assert res_add.success is True
    bot.send_to_group.assert_awaited_with(
        group_openid="G1", message="欢迎入群", event_id="evt-add-001"
    )

    # 3. INTERACTION_CREATE 必须使用 event_id，而不是把 interaction.id 当作 msg_id
    bot.send_to_group.reset_mock()
    inter_event = fake_qq_interaction_event("gm_verify:tok")
    res_inter = await executor.send_group_message(
        bot,  # type: ignore[arg-type]
        group_id="G1",
        message="验证通过",
        reply_event=inter_event,
    )
    assert res_inter.success is True
    bot.send_to_group.assert_awaited_with(
        group_openid="G1", message="验证通过", event_id="evt-inter-001"
    )

    # 4. GROUP_MESSAGE_CREATE 使用 msg_id
    bot.send_to_group.reset_mock()
    msg_event = fake_qq_group_message_event()
    res_msg = await executor.send_group_message(
        bot,  # type: ignore[arg-type]
        group_id="G1",
        message="收到消息",
        reply_event=msg_event,
    )
    assert res_msg.success is True
    bot.send_to_group.assert_awaited_with(
        group_openid="G1", message="收到消息", msg_id="qq-msg-001"
    )

    # 5. 若显式传入的 event_id 返回 40034027，应自动去掉 event_id 重试一次
    class FakeNonReplyableError(Exception):
        code = 40034027

        def __str__(self) -> str:
            return (
                "<ActionFailed: 400, code=40034027, "
                "message=请求参数event_id对应事件不能回复消息>"
            )

    bot.send_to_group = AsyncMock(
        side_effect=[
            FakeNonReplyableError(),
            SimpleNamespace(id="qq-sent-fallback"),
        ]
    )
    res_fb = await executor.send_group_message(
        bot,  # type: ignore[arg-type]
        group_id="G1",
        message="兜底提醒",
        event_id="evt-bad",
    )
    assert res_fb.success is True
    assert res_fb.message_id == "qq-sent-fallback"
    assert bot.send_to_group.await_count == 2
    assert bot.send_to_group.await_args_list[0].kwargs == {
        "group_openid": "G1",
        "message": "兜底提醒",
        "event_id": "evt-bad",
    }
    assert bot.send_to_group.await_args_list[1].kwargs == {
        "group_openid": "G1",
        "message": "兜底提醒",
    }

    # 6. UniMessage 含 @ 时优先走 msg_type=2 Markdown，失败时降级为纯文本
    from nonebot_plugin_alconna.uniseg import At, Text, UniMessage

    bot.post_group_messages = AsyncMock(return_value=SimpleNamespace(id="qq-md-1"))
    uni = UniMessage([Text("欢迎 "), At("user", "OPENID_U1"), Text("！")])
    res_md = await executor.send_group_message(
        bot,  # type: ignore[arg-type]
        group_id="G1",
        message=uni,
        event_id="evt-add",
    )
    assert res_md.success is True
    assert res_md.message_id == "qq-md-1"
    md_call = bot.post_group_messages.await_args
    assert md_call is not None
    md_kwargs = md_call.kwargs
    assert md_kwargs["msg_type"] == 2
    assert md_kwargs["markdown"].content == "欢迎 <@OPENID_U1>！"
    assert md_kwargs["event_id"] == "evt-add"

    bot.post_group_messages = AsyncMock(side_effect=RuntimeError("50056"))
    bot.get_group_member = AsyncMock(
        return_value=SimpleNamespace(member_role="member", username="阿强")
    )
    bot.send_to_group = AsyncMock(return_value=SimpleNamespace(id="qq-txt-1"))
    res_txt = await executor.send_group_message(
        bot,  # type: ignore[arg-type]
        group_id="G1",
        message=uni,
        event_id="evt-add",
    )
    assert res_txt.success is True
    bot.send_to_group.assert_awaited_once_with(
        group_openid="G1", message="欢迎 @阿强！", event_id="evt-add"
    )
