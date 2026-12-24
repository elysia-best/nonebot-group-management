from typing import Any

from pydantic import Field, BaseModel

from ..storage.schemas import MatchMode, PunishAction, GroupSettings, ReplyMatchMode


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: int
    username: str


class GroupSettingsUpdate(BaseModel):
    group_name: str | None = None
    settings: GroupSettings


class BannedWordCreate(BaseModel):
    pattern: str
    match_mode: MatchMode = MatchMode.CONTAINS
    action_override: PunishAction | None = None
    mute_duration_sec: int | None = None
    severity: int = 1
    enabled: bool = True


class BannedWordBatchCreate(BaseModel):
    patterns: list[str] = Field(default_factory=list)
    match_mode: MatchMode = MatchMode.CONTAINS
    action_override: PunishAction | None = None
    mute_duration_sec: int | None = None
    severity: int = 1


class BannedWordUpdate(BaseModel):
    pattern: str | None = None
    match_mode: MatchMode | None = None
    action_override: PunishAction | None = None
    mute_duration_sec: int | None = None
    severity: int | None = None
    enabled: bool | None = None


class AutoReplyCreate(BaseModel):
    name: str
    triggers: list[str]
    reply_template: str
    match_mode: ReplyMatchMode = ReplyMatchMode.CONTAINS
    priority: int = 10
    cooldown_sec: int = 5
    delete_trigger: bool = False
    auto_delete_sec: int = 0
    enabled: bool = True


class AutoReplyUpdate(BaseModel):
    name: str | None = None
    triggers: list[str] | None = None
    reply_template: str | None = None
    match_mode: ReplyMatchMode | None = None
    priority: int | None = None
    cooldown_sec: int | None = None
    delete_trigger: bool | None = None
    auto_delete_sec: int | None = None
    enabled: bool | None = None


class JoinRejectRequest(BaseModel):
    reason: str | None = None
    add_blacklist: bool = False


class BlacklistCreate(BaseModel):
    user_id: str
    reason: str = ""


class PaginatedResponse(BaseModel):
    items: list[dict[str, Any]]
    total: int
    page: int
    page_size: int
