import hmac
import random
import hashlib
import secrets
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass

from nonebot_plugin_alconna.uniseg import At, Text, UniMessage

from ..config import get_config
from .banned_words import normalize_text
from ..adapters.base import AdapterCapabilities
from ..storage.models import PendingVerificationRow
from ..storage.schemas import (
    ActionPlan,
    ActionType,
    VerifyMode,
    PunishAction,
    VerifyStatus,
    GroupSettings,
    PlannedAction,
)
from ..storage.repository import GroupManagementRepository


@dataclass
class VerifyOutcome:
    status: VerifyStatus
    plan: ActionPlan
    should_welcome: bool = False
    group_key: str = ""
    group_id: str = ""
    user_id: str = ""
    username: str = ""
    adapter: str = ""
    bot_self_id: str = ""


def _build_math_challenge() -> tuple[str, str]:
    a = random.randint(10, 49)
    b = random.randint(1, 29)
    if random.choice([True, False]):
        return f"请计算：{a} + {b} = ?", str(a + b)
    hi, lo = max(a, b), min(a, b)
    return f"请计算：{hi} - {lo} = ?", str(hi - lo)


def _generate_button_token(group_key: str, user_id: str) -> str:
    secret = get_config().gm_web_secret_key or "gm-default-verify-secret"
    nonce = secrets.token_hex(6)
    payload = f"{group_key}:{user_id}:{nonce}"
    sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()[:10]
    return f"{nonce}{sig}"


def render_verification_prompt(
    template: str,
    *,
    user_id: str,
    user_name: str,
    group_id: str,
    group_name: str,
    timeout_sec: int,
    question: str,
    max_attempts: int,
    adapter: str = "",
) -> UniMessage:
    """渲染入群验证提示 UniMessage（支持 {at}，未解析出昵称时自动转为 @用户）"""
    safe_group = group_name or group_id
    has_nickname = bool(user_name and user_name != user_id)

    def _replace_placeholders(segment: str) -> str:
        return (
            segment.replace("{user_id}", user_id)
            .replace("{group_name}", safe_group)
            .replace("{group_id}", group_id)
            .replace("{timeout}", str(timeout_sec))
            .replace("{question}", question)
            .replace("{attempts}", str(max_attempts))
        )

    msg = UniMessage()
    has_at = False
    if "{at}" in template:
        parts = template.split("{at}")
        for idx, part in enumerate(parts):
            if part:
                text = _replace_placeholders(part).replace(
                    "{user_name}", user_name if has_nickname else user_id
                )
                msg.append(Text(text))
            if idx < len(parts) - 1:
                msg.append(At("user", user_id))
                has_at = True
    elif "{user_name}" in template and not has_nickname:
        parts = template.split("{user_name}")
        for idx, part in enumerate(parts):
            if part:
                msg.append(Text(_replace_placeholders(part)))
            if idx < len(parts) - 1:
                msg.append(At("user", user_id))
                has_at = True
    else:
        rendered = _replace_placeholders(template).replace(
            "{user_name}", user_name if has_nickname else user_id
        )
        if rendered:
            msg.append(Text(rendered))

    if adapter == "QQ" and not has_at:
        msg = UniMessage([At("user", user_id), Text(" ")]) + msg
    return msg


def _build_user_notice_action(
    *,
    user_id: str,
    username: str,
    prefix: str = "",
    suffix: str = "",
    auto_delete_sec: int = 20,
) -> PlannedAction:
    has_nickname = bool(username and username != user_id)
    if has_nickname:
        text = f"{prefix}{username}{suffix}"
        return PlannedAction(
            action_type=ActionType.SEND_MESSAGE,
            target_user_id=user_id,
            text=text,
            auto_delete_sec=auto_delete_sec,
        )
    msg = UniMessage()
    if prefix:
        msg.append(Text(prefix))
    msg.append(At("user", user_id))
    if suffix:
        msg.append(Text(suffix))
    return PlannedAction(
        action_type=ActionType.SEND_MESSAGE,
        target_user_id=user_id,
        text=f"{prefix}{user_id}{suffix}",
        auto_delete_sec=auto_delete_sec,
        metadata={"uni_message": msg},
    )


class VerificationEngine:
    """入群后群内验证状态机（算术题/问答/按钮，不支持按钮的适配器自动降级）"""

    def __init__(self, repo: GroupManagementRepository) -> None:
        self.repo = repo

    def _select_challenge(
        self,
        group_key: str,
        user_id: str,
        settings: GroupSettings,
        capabilities: AdapterCapabilities,
    ) -> tuple[VerifyMode, str, str, str | None]:
        cfg = settings.verification
        mode = cfg.mode

        if mode == VerifyMode.BUTTON:
            if capabilities.button_interaction:
                token = _generate_button_token(group_key, user_id)
                return VerifyMode.BUTTON, "请点击下方按钮完成入群验证", token, token
            # 自动降级为文本算术题
            q, ans = _build_math_challenge()
            return VerifyMode.MATH, q, ans, None

        if mode == VerifyMode.QA and cfg.qa_pool:
            rule = random.choice(cfg.qa_pool)
            answers = "|".join(a.strip() for a in rule.expected_answers if a.strip())
            if answers:
                return VerifyMode.QA, rule.question, answers, None

        q, ans = _build_math_challenge()
        return VerifyMode.MATH, q, ans, None

    async def start_verification(
        self,
        *,
        group_key: str,
        adapter: str,
        bot_self_id: str,
        group_id: str,
        user_id: str,
        username: str,
        settings: GroupSettings,
        capabilities: AdapterCapabilities,
        group_name: str = "",
    ) -> tuple[PendingVerificationRow, ActionPlan]:
        cfg = settings.verification
        actual_mode, question, expected_answer, button_token = self._select_challenge(
            group_key, user_id, settings, capabilities
        )
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=cfg.timeout_sec)

        row = await self.repo.create_verification(
            group_key=group_key,
            adapter=adapter,
            bot_self_id=bot_self_id,
            group_id=group_id,
            user_id=user_id,
            username=username,
            mode=actual_mode.value,
            question=question,
            expected_answer=expected_answer,
            button_token=button_token,
            max_attempts=cfg.max_attempts,
            expires_at=expires_at,
        )

        actions: list[PlannedAction] = []
        if cfg.mute_before_verify and actual_mode != VerifyMode.BUTTON:
            # 文本答题模式不能禁言用户（否则无法回复答案）；按钮验证允许预禁言
            pass
        elif cfg.mute_before_verify and actual_mode == VerifyMode.BUTTON:
            actions.append(
                PlannedAction(
                    action_type=ActionType.MUTE,
                    target_user_id=user_id,
                    duration_sec=cfg.timeout_sec,
                    reason="等待完成入群验证",
                )
            )

        prompt_msg = render_verification_prompt(
            cfg.prompt_template,
            user_id=user_id,
            user_name=username,
            group_id=group_id,
            group_name=group_name,
            timeout_sec=cfg.timeout_sec,
            question=question,
            max_attempts=cfg.max_attempts,
            adapter=adapter,
        )
        actions.append(
            PlannedAction(
                action_type=ActionType.SEND_MESSAGE,
                target_user_id=user_id,
                text=prompt_msg.extract_plain_text(),
                auto_delete_sec=cfg.auto_delete_prompt_sec,
                metadata={
                    "verification_id": row.id,
                    "button_token": button_token,
                    "uni_message": prompt_msg,
                },
            )
        )
        return row, ActionPlan(
            module="verification",
            reason=f"启动入群验证 ({actual_mode.value})",
            actions=actions,
        )

    def _check_answer_match(self, row: PendingVerificationRow, answer: str) -> bool:
        ans_norm = normalize_text(answer, strip_separators=False).strip()
        if not ans_norm:
            return False
        if row.mode == VerifyMode.MATH.value:
            return ans_norm == row.expected_answer.strip()
        if row.mode == VerifyMode.QA.value:
            candidates = [
                normalize_text(c, strip_separators=False).strip()
                for c in row.expected_answer.split("|")
                if c.strip()
            ]
            return any(c in ans_norm for c in candidates)
        if row.mode == VerifyMode.BUTTON.value and row.button_token:
            return hmac.compare_digest(
                ans_norm, row.button_token.casefold()
            ) or ans_norm.startswith(row.button_token[:6].casefold())
        return False

    def _build_timeout_actions(
        self, row: PendingVerificationRow, settings: GroupSettings, reason: str
    ) -> list[PlannedAction]:
        cfg = settings.verification
        actions: list[PlannedAction] = []
        if row.prompt_message_id:
            actions.append(
                PlannedAction(
                    action_type=ActionType.DELETE_MESSAGE,
                    message_id=row.prompt_message_id,
                )
            )
        if cfg.timeout_action == PunishAction.KICK:
            actions.append(
                PlannedAction(
                    action_type=ActionType.KICK,
                    target_user_id=row.user_id,
                    reject_future=False,
                    reason=reason,
                )
            )
        elif cfg.timeout_action == PunishAction.BAN:
            actions.append(
                PlannedAction(
                    action_type=ActionType.BAN,
                    target_user_id=row.user_id,
                    reject_future=True,
                    reason=reason,
                )
            )
        elif cfg.timeout_action == PunishAction.MUTE:
            actions.append(
                PlannedAction(
                    action_type=ActionType.MUTE,
                    target_user_id=row.user_id,
                    duration_sec=cfg.timeout_mute_sec,
                    reason=reason,
                )
            )
        actions.append(
            _build_user_notice_action(
                user_id=row.user_id,
                username=row.username,
                prefix="成员 ",
                suffix=f" {reason}，已按规则执行 {cfg.timeout_action.value}。",
                auto_delete_sec=30,
            )
        )
        return actions

    @staticmethod
    def _resolve_display_name(row: PendingVerificationRow, username: str = "") -> str:
        if row.username and row.username != row.user_id:
            return row.username
        if username and username != row.user_id:
            return username
        return row.username or row.user_id

    async def submit_answer(
        self,
        group_key: str,
        user_id: str,
        answer_text: str,
        settings: GroupSettings,
        *,
        message_id: str | None = None,
        username: str = "",
    ) -> VerifyOutcome | None:
        row = await self.repo.get_active_verification(group_key, user_id)
        if row is None:
            return None

        display_name = self._resolve_display_name(row, username)
        if display_name != row.username:
            await self.repo.update_verification(row.id, username=display_name)
            row.username = display_name

        now = datetime.now(timezone.utc)
        expires = (
            row.expires_at
            if row.expires_at.tzinfo is not None
            else row.expires_at.replace(tzinfo=timezone.utc)
        )
        if now >= expires:
            await self.repo.update_verification(
                row.id, status=VerifyStatus.TIMEOUT.value
            )
            actions = self._build_timeout_actions(row, settings, "入群验证超时")
            return VerifyOutcome(
                status=VerifyStatus.TIMEOUT,
                plan=ActionPlan(
                    module="verification", reason="验证超时", actions=actions
                ),
                group_key=row.group_key,
                group_id=row.group_id,
                user_id=row.user_id,
                username=row.username,
                adapter=row.adapter,
                bot_self_id=row.bot_self_id,
            )

        if self._check_answer_match(row, answer_text):
            await self.repo.update_verification(
                row.id, status=VerifyStatus.PASSED.value
            )
            actions: list[PlannedAction] = []
            if message_id:
                actions.append(
                    PlannedAction(
                        action_type=ActionType.DELETE_MESSAGE, message_id=message_id
                    )
                )
            if row.prompt_message_id:
                actions.append(
                    PlannedAction(
                        action_type=ActionType.DELETE_MESSAGE,
                        message_id=row.prompt_message_id,
                    )
                )
            if (
                settings.verification.mute_before_verify
                and row.mode == VerifyMode.BUTTON.value
            ):
                actions.append(
                    PlannedAction(
                        action_type=ActionType.UNMUTE,
                        target_user_id=row.user_id,
                    )
                )
            actions.append(
                _build_user_notice_action(
                    user_id=row.user_id,
                    username=row.username,
                    suffix=" 验证通过！",
                    auto_delete_sec=20,
                )
            )
            return VerifyOutcome(
                status=VerifyStatus.PASSED,
                plan=ActionPlan(
                    module="verification", reason="验证通过", actions=actions
                ),
                should_welcome=True,
                group_key=row.group_key,
                group_id=row.group_id,
                user_id=row.user_id,
                username=row.username,
                adapter=row.adapter,
                bot_self_id=row.bot_self_id,
            )

        new_attempts = row.attempts + 1
        if new_attempts >= row.max_attempts:
            await self.repo.update_verification(
                row.id, attempts=new_attempts, status=VerifyStatus.FAILED.value
            )
            actions = self._build_timeout_actions(row, settings, "入群验证错误次数超限")
            return VerifyOutcome(
                status=VerifyStatus.FAILED,
                plan=ActionPlan(
                    module="verification", reason="验证失败", actions=actions
                ),
                group_key=row.group_key,
                group_id=row.group_id,
                user_id=row.user_id,
                username=row.username,
                adapter=row.adapter,
                bot_self_id=row.bot_self_id,
            )

        await self.repo.update_verification(row.id, attempts=new_attempts)
        remaining = row.max_attempts - new_attempts
        actions = []
        if message_id:
            actions.append(
                PlannedAction(
                    action_type=ActionType.DELETE_MESSAGE, message_id=message_id
                )
            )
        actions.append(
            PlannedAction(
                action_type=ActionType.SEND_MESSAGE,
                target_user_id=row.user_id,
                text=f"答案不正确，请重试（{row.question}，剩余 {remaining} 次机会）。",
                auto_delete_sec=20,
            )
        )
        return VerifyOutcome(
            status=VerifyStatus.PENDING,
            plan=ActionPlan(
                module="verification", reason="验证答案错误", actions=actions
            ),
            group_key=row.group_key,
            group_id=row.group_id,
            user_id=row.user_id,
            username=row.username,
            adapter=row.adapter,
            bot_self_id=row.bot_self_id,
        )

    async def submit_button_token(
        self,
        token: str,
        user_id: str,
        *,
        username: str = "",
    ) -> VerifyOutcome | None:
        row = await self.repo.get_verification_by_token(token)
        if row is None or row.user_id != user_id:
            return None
        display_name = self._resolve_display_name(row, username)
        settings = await self.repo.get_group_settings(row.group_key)
        await self.repo.update_verification(
            row.id, status=VerifyStatus.PASSED.value, username=display_name
        )
        row.username = display_name
        actions: list[PlannedAction] = [
            PlannedAction(action_type=ActionType.UNMUTE, target_user_id=row.user_id)
        ]
        if row.prompt_message_id:
            actions.append(
                PlannedAction(
                    action_type=ActionType.DELETE_MESSAGE,
                    message_id=row.prompt_message_id,
                )
            )
        actions.append(
            _build_user_notice_action(
                user_id=row.user_id,
                username=row.username,
                suffix=" 按钮验证通过！",
                auto_delete_sec=20,
            )
        )
        _ = settings
        return VerifyOutcome(
            status=VerifyStatus.PASSED,
            plan=ActionPlan(
                module="verification", reason="按钮验证通过", actions=actions
            ),
            should_welcome=True,
            group_key=row.group_key,
            group_id=row.group_id,
            user_id=row.user_id,
            username=row.username,
            adapter=row.adapter,
            bot_self_id=row.bot_self_id,
        )

    async def process_timeouts(
        self, now: datetime | None = None
    ) -> list[VerifyOutcome]:
        expired_rows = await self.repo.list_expired_verifications(now=now)
        outcomes: list[VerifyOutcome] = []
        for row in expired_rows:
            await self.repo.update_verification(
                row.id, status=VerifyStatus.TIMEOUT.value
            )
            settings = await self.repo.get_group_settings(row.group_key)
            actions = self._build_timeout_actions(row, settings, "入群验证超时")
            if settings.verification.timeout_action == PunishAction.BAN:
                await self.repo.add_blacklist(
                    row.group_key,
                    row.user_id,
                    reason="入群验证超时",
                    operator_id="system",
                )
            outcomes.append(
                VerifyOutcome(
                    status=VerifyStatus.TIMEOUT,
                    plan=ActionPlan(
                        module="verification", reason="验证超时", actions=actions
                    ),
                    group_key=row.group_key,
                    group_id=row.group_id,
                    user_id=row.user_id,
                    username=row.username,
                    adapter=row.adapter,
                    bot_self_id=row.bot_self_id,
                )
            )
        return outcomes
