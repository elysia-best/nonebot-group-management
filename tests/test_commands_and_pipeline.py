import pytest
import nonebot
from fake import fake_group_message_event_v11
from nonebug import App
from nonebot.adapters.onebot.v11 import Bot, Message
from nonebot.adapters.onebot.v11 import Adapter as OnebotV11Adapter
from nonebot.adapters.onebot.v11.event import Sender


@pytest.mark.asyncio
async def test_gm_command_permission_and_settings(app: App, isolated_service):
    from nonebot_plugin_group_management.commands import gm_cmd

    # 普通成员应被拦截
    member_event = fake_group_message_event_v11(
        group_id=777777,
        user_id=10001,
        message=Message("/gm status"),
        sender=Sender(nickname="member", role="member"),
    )
    async with app.test_matcher(gm_cmd) as ctx:
        adapter = nonebot.get_adapter(OnebotV11Adapter)
        bot = ctx.create_bot(base=Bot, adapter=adapter)
        ctx.receive_event(bot, member_event)
        ctx.should_call_api(
            "get_group_info",
            {"group_id": 777777},
            {"group_id": 777777, "group_name": "测试群"},
        )
        ctx.should_call_api(
            "get_group_member_info",
            {"group_id": 777777, "user_id": 10001, "no_cache": True},
            {
                "user_id": 10001,
                "nickname": "member",
                "card": "",
                "role": "member",
                "sex": "unknown",
            },
        )
        ctx.should_call_send(
            member_event,
            "权限不足：仅群管理员、群主或超级用户可执行群管指令。",
            result=None,
            bot=bot,
        )
        ctx.should_finished()

    # 管理员执行 /gm verify on 应持久化生效
    admin_event = fake_group_message_event_v11(
        group_id=777777,
        user_id=10002,
        message=Message("/gm verify on"),
        sender=Sender(nickname="admin", role="admin"),
    )
    async with app.test_matcher(gm_cmd) as ctx:
        adapter = nonebot.get_adapter(OnebotV11Adapter)
        bot = ctx.create_bot(base=Bot, adapter=adapter)
        ctx.receive_event(bot, admin_event)
        ctx.should_call_api(
            "get_group_info",
            {"group_id": 777777},
            {"group_id": 777777, "group_name": "测试群"},
        )
        ctx.should_call_api(
            "get_group_member_info",
            {"group_id": 777777, "user_id": 10002, "no_cache": True},
            {
                "user_id": 10002,
                "nickname": "admin",
                "card": "",
                "role": "admin",
                "sex": "unknown",
            },
        )
        ctx.should_call_send(
            admin_event, Message("已开启入群后验证。"), result=None, bot=bot
        )
        ctx.should_finished()

    settings = await isolated_service.repo.get_group_settings("OneBot V11:777777")
    assert settings.verification.enabled is True
