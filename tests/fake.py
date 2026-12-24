from typing import TYPE_CHECKING, Literal
from datetime import datetime, timezone

if TYPE_CHECKING:
    from nonebot.adapters.qq import (
        GroupMemberAddEvent,
        GroupJoinRequestEvent,
        GroupMemberRemoveEvent,
        InteractionCreateEvent,
        GroupMessageCreateEvent,
    )
    from nonebot.adapters.onebot.v11 import GroupMessageEvent as GroupMessageEventV11
    from nonebot.adapters.onebot.v11 import GroupRequestEvent as GroupRequestEventV11
    from nonebot.adapters.onebot.v11 import (
        PrivateMessageEvent as PrivateMessageEventV11,
    )
    from nonebot.adapters.onebot.v11 import (
        GroupDecreaseNoticeEvent as GroupDecreaseNoticeEventV11,
    )
    from nonebot.adapters.onebot.v11 import (
        GroupIncreaseNoticeEvent as GroupIncreaseNoticeEventV11,
    )


def fake_group_message_event_v11(**field) -> "GroupMessageEventV11":
    import random

    from pydantic import create_model
    from nonebot.adapters.onebot.v11 import Message, GroupMessageEvent
    from nonebot.adapters.onebot.v11.event import Reply, Sender

    _Fake = create_model("_Fake", __base__=GroupMessageEvent)

    class FakeEvent(_Fake):
        time: int = 1000000
        self_id: int = 1
        post_type: Literal["message"] = "message"
        sub_type: str = "normal"
        user_id: int = 12345678
        message_type: Literal["group"] = "group"
        group_id: int = 87654321
        message_id: int = random.randint(1, 10000000)
        message: Message = Message("test")
        original_message: Message = Message("test")
        raw_message: str = "test"
        font: int = 0
        sender: Sender = Sender(
            card="",
            nickname="test",
            role="member",
        )
        to_me: bool = False
        reply: Reply | None = None

    return FakeEvent(**field)


def fake_private_message_event_v11(**field) -> "PrivateMessageEventV11":
    from pydantic import create_model
    from nonebot.adapters.onebot.v11 import Message, PrivateMessageEvent
    from nonebot.adapters.onebot.v11.event import Sender

    _Fake = create_model("_Fake", __base__=PrivateMessageEvent)

    class FakeEvent(_Fake):
        time: int = 1000000
        self_id: int = 1
        post_type: Literal["message"] = "message"
        sub_type: str = "friend"
        user_id: int = 10
        message_type: Literal["private"] = "private"
        message_id: int = 1
        message: Message = Message("test")
        original_message: Message = Message("test")
        raw_message: str = "test"
        font: int = 0
        sender: Sender = Sender(nickname="test")
        to_me: bool = False

    return FakeEvent(**field)


def fake_group_request_event_v11(**field) -> "GroupRequestEventV11":
    from nonebot.adapters.onebot.v11 import GroupRequestEvent

    defaults = {
        "time": 1000000,
        "self_id": 1,
        "post_type": "request",
        "request_type": "group",
        "sub_type": "add",
        "group_id": 87654321,
        "user_id": 12345678,
        "comment": "hello",
        "flag": "flag-123",
    }
    defaults.update(field)
    return GroupRequestEvent(**defaults)


def fake_group_increase_notice_v11(**field) -> "GroupIncreaseNoticeEventV11":
    from nonebot.adapters.onebot.v11 import GroupIncreaseNoticeEvent

    defaults = {
        "time": 1000000,
        "self_id": 1,
        "post_type": "notice",
        "notice_type": "group_increase",
        "sub_type": "approve",
        "group_id": 87654321,
        "user_id": 12345678,
        "operator_id": 99999,
    }
    defaults.update(field)
    return GroupIncreaseNoticeEvent(**defaults)


def fake_group_decrease_notice_v11(**field) -> "GroupDecreaseNoticeEventV11":
    from nonebot.adapters.onebot.v11 import GroupDecreaseNoticeEvent

    defaults = {
        "time": 1000000,
        "self_id": 1,
        "post_type": "notice",
        "notice_type": "group_decrease",
        "sub_type": "leave",
        "group_id": 87654321,
        "user_id": 12345678,
        "operator_id": 12345678,
    }
    defaults.update(field)
    return GroupDecreaseNoticeEvent(**defaults)


def fake_qq_join_request_event(**field) -> "GroupJoinRequestEvent":
    from nonebot.adapters.qq.event import GroupJoinRequestEvent
    from nonebot.adapters.qq.models.qq import VerifyInfo

    defaults = {
        "join_request_id": "jr-001",
        "group_openid": "GROUP_OPENID_1",
        "member_openid": "USER_OPENID_1",
        "username": "NewMember",
        "apply_at": datetime.now(timezone.utc),
        "apply_source": "self_apply",
        "bot": False,
        "verify_info": VerifyInfo(method="verify_message", verify_message="NoneBot"),
        "event_id": "evt-qq-001",
    }
    defaults.update(field)
    return GroupJoinRequestEvent(**defaults)


def fake_qq_member_add_event(**field) -> "GroupMemberAddEvent":
    from nonebot.adapters.qq.event import GroupMemberAddEvent

    defaults = {
        "timestamp": datetime.now(timezone.utc),
        "group_openid": "GROUP_OPENID_1",
        "member_openid": "USER_OPENID_1",
        "event_id": "evt-add-001",
    }
    defaults.update(field)
    return GroupMemberAddEvent(**defaults)


def fake_qq_member_remove_event(**field) -> "GroupMemberRemoveEvent":
    from nonebot.adapters.qq.event import GroupMemberRemoveEvent

    defaults = {
        "timestamp": datetime.now(timezone.utc),
        "group_openid": "GROUP_OPENID_1",
        "member_openid": "USER_OPENID_1",
        "event_id": "evt-rem-001",
    }
    defaults.update(field)
    return GroupMemberRemoveEvent(**defaults)


def fake_qq_group_message_event(**field) -> "GroupMessageCreateEvent":
    from nonebot.adapters.qq.event import GroupMessageCreateEvent
    from nonebot.adapters.qq.models.qq import GroupMemberAuthor

    defaults = {
        "id": "qq-msg-001",
        "content": "hello",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "author": GroupMemberAuthor(
            id="USER_OPENID_1",
            member_openid="USER_OPENID_1",
            bot=False,
            member_role="admin",
        ),
        "group_id": "GROUP_OPENID_1",
        "group_openid": "GROUP_OPENID_1",
        "event_id": "evt-msg-001",
    }
    defaults.update(field)
    return GroupMessageCreateEvent(**defaults)


def fake_qq_interaction_event(button_data: str, **field) -> "InteractionCreateEvent":
    from nonebot.adapters.qq.event import InteractionCreateEvent
    from nonebot.adapters.qq.models.common import (
        ButtonInteractionData,
        ButtonInteractionResolved,
    )

    defaults = {
        "id": "inter-001",
        "type": 11,
        "version": 1,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "scene": "group",
        "chat_type": 1,
        "group_openid": "GROUP_OPENID_1",
        "group_member_openid": "USER_OPENID_1",
        "application_id": "app-001",
        "data": ButtonInteractionData(
            resolved=ButtonInteractionResolved(
                button_data=button_data,
                button_id="gm_verify_btn",
            )
        ),
        "event_id": "evt-inter-001",
    }
    defaults.update(field)
    return InteractionCreateEvent(**defaults)
