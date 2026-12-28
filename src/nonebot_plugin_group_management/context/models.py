from enum import IntEnum
from typing import Any
from dataclasses import field, dataclass


class RoleLevel(IntEnum):
    """统一权限等级"""

    MEMBER = 1
    ADMIN = 10
    OWNER = 100
    SUPERUSER = 1000


def make_group_key(adapter_name: str, group_id: str) -> str:
    return f"{adapter_name}:{group_id}"


@dataclass(frozen=True)
class UserProfile:
    """跨适配器扩展用户画像（昵称、等级、个人签名）"""

    nickname: str = ""
    level: int | None = None
    bio: str = ""


@dataclass
class UnifiedContext:
    """跨适配器统一群组事件上下文"""

    adapter_name: str
    bot_self_id: str
    group_id: str
    group_key: str
    user_id: str
    group_name: str = ""
    user_name: str = ""
    user_level: int | None = None
    user_bio: str = ""
    role_level: RoleLevel = RoleLevel.MEMBER
    message_id: str | None = None
    event_id: str | None = None
    plain_text: str = ""
    mention_count: int = 0
    raw_event: Any = None
    uninfo_session: Any = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_admin(self) -> bool:
        return self.role_level >= RoleLevel.ADMIN

    @property
    def is_owner(self) -> bool:
        return self.role_level >= RoleLevel.OWNER

    @property
    def is_superuser(self) -> bool:
        return self.role_level >= RoleLevel.SUPERUSER
