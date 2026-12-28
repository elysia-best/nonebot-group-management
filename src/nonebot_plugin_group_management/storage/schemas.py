from enum import Enum
from typing import Any

from pydantic import Field, BaseModel


class JoinAuditMode(str, Enum):
    AUTO = "auto"
    MANUAL = "manual"
    HYBRID = "hybrid"


class VerifyMode(str, Enum):
    MATH = "math"
    QA = "qa"
    BUTTON = "button"


class MatchMode(str, Enum):
    CONTAINS = "contains"
    EXACT = "exact"
    REGEX = "regex"
    FUZZY = "fuzzy"


class ReplyMatchMode(str, Enum):
    EXACT = "exact"
    CONTAINS = "contains"
    PREFIX = "prefix"
    REGEX = "regex"


class PunishAction(str, Enum):
    NONE = "none"
    DELETE = "delete"
    WARN = "warn"
    MUTE = "mute"
    KICK = "kick"
    BAN = "ban"


class JoinRequestStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    AUTO_APPROVED = "auto_approved"
    EXPIRED = "expired"


class VerifyStatus(str, Enum):
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class ActionType(str, Enum):
    DELETE_MESSAGE = "delete_message"
    SEND_MESSAGE = "send_message"
    MUTE = "mute"
    UNMUTE = "unmute"
    KICK = "kick"
    BAN = "ban"
    APPROVE_JOIN = "approve_join"
    REJECT_JOIN = "reject_join"


class QARule(BaseModel):
    question: str
    expected_answers: list[str] = Field(default_factory=list)
    match_mode: MatchMode = MatchMode.CONTAINS


class JoinAuditConfig(BaseModel):
    """入群申请预审配置"""

    enabled: bool = True
    mode: JoinAuditMode = JoinAuditMode.HYBRID
    accept_keywords: list[str] = Field(default_factory=list)
    reject_keywords: list[str] = Field(default_factory=list)
    qa_rules: list[QARule] = Field(default_factory=list)
    risk_auto_reject_score: int = Field(default=80, ge=1, le=100)
    risk_manual_score: int = Field(default=40, ge=0, le=100)
    reject_bots: bool = True
    auto_reject_empty_comment: bool = False
    reject_reason_template: str = "未通过入群审核：{reason}"
    notify_group_on_manual: bool = True
    enable_level_check: bool = True
    new_account_level_threshold: int = Field(default=10, ge=1, le=100)
    very_low_level_threshold: int = Field(default=5, ge=1, le=100)
    veteran_level_threshold: int = Field(default=32, ge=1, le=200)


class VerificationConfig(BaseModel):
    """入群后群内验证配置"""

    enabled: bool = False
    mode: VerifyMode = VerifyMode.MATH
    timeout_sec: int = Field(default=120, ge=15, le=3600)
    max_attempts: int = Field(default=3, ge=1, le=10)
    mute_before_verify: bool = True
    timeout_action: PunishAction = PunishAction.KICK
    timeout_mute_sec: int = Field(default=3600, ge=60)
    qa_pool: list[QARule] = Field(default_factory=list)
    prompt_template: str = (
        "欢迎 {user_name}！请在 {timeout} 秒内完成验证：{question}"
        "（剩余 {attempts} 次机会）"
    )
    auto_delete_prompt_sec: int = Field(default=0, ge=0)


class WelcomeConfig(BaseModel):
    """进群欢迎配置"""

    enabled: bool = False
    template: str = "欢迎 {at} 加入 {group_name}！请先阅读群公告并文明发言。"
    image_url: str | None = None
    wait_for_verify: bool = True
    auto_delete_sec: int = Field(default=0, ge=0)


class BannedWordConfig(BaseModel):
    """违禁词模块配置"""

    enabled: bool = True
    exempt_admins: bool = True
    default_action: PunishAction = PunishAction.WARN
    delete_message: bool = True
    mute_duration_sec: int = Field(default=600, ge=60)
    normalize_fuzzy: bool = True


class AntiSpamConfig(BaseModel):
    """反垃圾模块配置"""

    enabled: bool = True
    exempt_admins: bool = True
    flood_enabled: bool = True
    flood_window_sec: int = Field(default=10, ge=2, le=300)
    flood_max_messages: int = Field(default=6, ge=2, le=100)
    repeat_enabled: bool = True
    repeat_window_sec: int = Field(default=30, ge=5, le=600)
    repeat_max_count: int = Field(default=3, ge=2, le=50)
    repeat_similarity: float = Field(default=0.85, ge=0.5, le=1.0)
    max_message_length: int = Field(default=0, ge=0, le=10000)
    max_mentions: int = Field(default=5, ge=0, le=100)
    block_links: bool = False
    link_whitelist: list[str] = Field(default_factory=list)
    new_member_strict_minutes: int = Field(default=10, ge=0, le=1440)
    action: PunishAction = PunishAction.WARN
    delete_message: bool = True
    mute_duration_sec: int = Field(default=600, ge=60)


class EscalationStep(BaseModel):
    """阶梯惩罚规则"""

    count: int = Field(ge=1, le=100)
    action: PunishAction
    duration_sec: int = Field(default=3600, ge=0)


class PunishmentConfig(BaseModel):
    """惩罚与警告衰减配置"""

    warn_ttl_hours: int = Field(default=72, ge=1, le=8760)
    warn_threshold: int = Field(default=3, ge=1, le=50)
    warn_escalation_action: PunishAction = PunishAction.MUTE
    warn_escalation_mute_sec: int = Field(default=3600, ge=60)
    escalation_steps: list[EscalationStep] = Field(default_factory=list)
    notify_on_punish: bool = True


class AIConfig(BaseModel):
    """分群 AI 智能审核与群管配置"""

    enabled: bool = False
    provider_id: int | None = None
    join_audit_enabled: bool = True
    message_audit_enabled: bool = True
    exempt_admins: bool = True
    custom_rules: str = Field(default="", max_length=1000)
    message_violation_threshold: int = Field(default=70, ge=1, le=100)
    message_default_action: PunishAction = PunishAction.WARN
    max_auto_action: PunishAction = PunishAction.MUTE
    delete_violation_message: bool = True
    mute_duration_sec: int = Field(default=600, ge=60)
    min_message_length: int = Field(default=4, ge=0, le=500)


class GroupSettings(BaseModel):
    """单个群的完整配置模型（前后端与决策层共享）"""

    join_audit: JoinAuditConfig = Field(default_factory=JoinAuditConfig)
    verification: VerificationConfig = Field(default_factory=VerificationConfig)
    welcome: WelcomeConfig = Field(default_factory=WelcomeConfig)
    banned_words: BannedWordConfig = Field(default_factory=BannedWordConfig)
    anti_spam: AntiSpamConfig = Field(default_factory=AntiSpamConfig)
    punishment: PunishmentConfig = Field(default_factory=PunishmentConfig)
    ai: AIConfig = Field(default_factory=AIConfig)


class PlannedAction(BaseModel):
    """平台无关的单一执行动作"""

    action_type: ActionType
    target_user_id: str | None = None
    message_id: str | None = None
    duration_sec: int = 0
    text: str | None = None
    reason: str | None = None
    reject_future: bool = False
    request_token: str | None = None
    sub_type: str | None = None
    auto_delete_sec: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)


class ActionPlan(BaseModel):
    """决策层生成的动作计划"""

    module: str
    reason: str = ""
    actions: list[PlannedAction] = Field(default_factory=list)
    escalated_from_warn: bool = False
    warn_count: int = 0


class ViolationResult(BaseModel):
    """违禁词或反垃圾检测命中结果"""

    source: str  # "banned_word" | "anti_spam"
    rule_id: int | None = None
    reason: str
    matched_text: str = ""
    action: PunishAction
    delete_message: bool = True
    mute_duration_sec: int = 600


class AutoReplyMatch(BaseModel):
    """自动回复命中结果"""

    rule_id: int
    rule_name: str
    reply_text: str
    delete_trigger: bool = False
    auto_delete_sec: int = 0


class JoinDecision(BaseModel):
    """入群申请预审结果"""

    request_id: int
    decision: str  # "approve" | "reject" | "manual" | "auto_approved"
    risk_score: int = 0
    risk_reasons: list[str] = Field(default_factory=list)
    reject_reason: str | None = None
    add_blacklist: bool = False


class AIJoinAuditResult(BaseModel):
    """AI 入群审核结构化输出"""

    risk_score: int = Field(default=50, ge=0, le=100)
    decision: str = "manual"  # "approve" | "reject" | "manual"
    reason: str = ""
    prompt_injection_detected: bool = False
    provider_name: str = ""
    model: str = ""
    fallback: bool = False


class AIMessageAuditResult(BaseModel):
    """AI 群消息审核结构化输出"""

    violation: bool = False
    risk_score: int = Field(default=0, ge=0, le=100)
    category: str = ""
    suggested_action: PunishAction = PunishAction.NONE
    reason: str = ""
    prompt_injection_detected: bool = False
    provider_name: str = ""
    model: str = ""
    fallback: bool = False
