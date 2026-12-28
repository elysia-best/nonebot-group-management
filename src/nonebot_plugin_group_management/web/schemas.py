from typing import Any

from pydantic import Field, BaseModel, field_validator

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


def _validate_http_url(value: str) -> str:
    url = value.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise ValueError("base_url 必须以 http:// 或 https:// 开头")
    host = url.split("://", 1)[1].split("/", 1)[0].strip()
    if not host:
        raise ValueError("base_url 缺少有效主机名")
    return url


class AIProviderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    base_url: str = Field(
        default="https://api.openai.com/v1", min_length=1, max_length=512
    )
    api_key: str = ""
    model: str = Field(min_length=1, max_length=128)
    timeout_sec: int = Field(default=15, ge=3, le=120)
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    max_tokens: int = Field(default=512, ge=64, le=4096)
    enabled: bool = True
    is_default: bool = False

    @field_validator("name", "model")
    @classmethod
    def _strip_non_empty(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("字段不能为空")
        return s

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, v: str) -> str:
        return _validate_http_url(v)


class AIProviderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    api_key: str | None = None
    model: str | None = Field(default=None, min_length=1, max_length=128)
    timeout_sec: int | None = Field(default=None, ge=3, le=120)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=64, le=4096)
    enabled: bool | None = None
    is_default: bool | None = None

    @field_validator("name", "model")
    @classmethod
    def _strip_optional_non_empty(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if not s:
            raise ValueError("字段不能为空")
        return s

    @field_validator("base_url")
    @classmethod
    def _check_optional_base_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_http_url(v)
