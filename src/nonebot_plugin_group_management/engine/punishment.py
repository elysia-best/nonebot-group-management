from datetime import datetime, timezone, timedelta

from ..storage.schemas import (
    ActionPlan,
    ActionType,
    PunishAction,
    GroupSettings,
    PlannedAction,
)
from ..storage.repository import GroupManagementRepository


def _format_duration(seconds: int) -> str:
    if seconds >= 86400 and seconds % 86400 == 0:
        return f"{seconds // 86400} 天"
    if seconds >= 3600 and seconds % 3600 == 0:
        return f"{seconds // 3600} 小时"
    if seconds >= 60:
        return f"{max(seconds // 60, 1)} 分钟"
    return f"{seconds} 秒"


class PunishmentEngine:
    """统一阶梯惩罚引擎（警告累加 / 有效期衰减 / 阈值升级 / 拉黑联动）"""

    def __init__(self, repo: GroupManagementRepository) -> None:
        self.repo = repo

    def _resolve_escalation(
        self, active_count: int, settings: GroupSettings
    ) -> tuple[PunishAction, int] | None:
        cfg = settings.punishment
        if cfg.escalation_steps:
            matched_step = None
            for step in sorted(cfg.escalation_steps, key=lambda s: s.count):
                if active_count >= step.count:
                    matched_step = step
            if matched_step is not None and matched_step.action not in (
                PunishAction.NONE,
                PunishAction.WARN,
            ):
                dur = (
                    matched_step.duration_sec
                    if matched_step.duration_sec > 0
                    else cfg.warn_escalation_mute_sec
                )
                return matched_step.action, dur
            return None

        if active_count >= cfg.warn_threshold and cfg.warn_escalation_action not in (
            PunishAction.NONE,
            PunishAction.WARN,
        ):
            return cfg.warn_escalation_action, cfg.warn_escalation_mute_sec
        return None

    async def evaluate_punishment(
        self,
        *,
        group_key: str,
        user_id: str,
        user_name: str,
        source: str,
        reason: str,
        action: PunishAction,
        settings: GroupSettings,
        message_id: str | None = None,
        delete_message: bool = False,
        mute_duration_sec: int = 600,
        operator_id: str = "system",
    ) -> ActionPlan:
        actions: list[PlannedAction] = []
        if (delete_message or action == PunishAction.DELETE) and message_id:
            actions.append(
                PlannedAction(
                    action_type=ActionType.DELETE_MESSAGE,
                    target_user_id=user_id,
                    message_id=message_id,
                )
            )

        escalated = False
        warn_count = 0
        final_action = action
        final_mute_sec = mute_duration_sec
        notice_text = ""
        display_user = user_name or user_id

        if action == PunishAction.WARN:
            now = datetime.now(timezone.utc)
            expires_at = now + timedelta(hours=settings.punishment.warn_ttl_hours)
            await self.repo.add_warning(
                group_key=group_key,
                user_id=user_id,
                reason=reason,
                source=source,
                operator_id=operator_id,
                expires_at=expires_at,
            )
            warn_count = await self.repo.count_active_warnings(
                group_key, user_id, now=now
            )
            escalation = self._resolve_escalation(warn_count, settings)
            if escalation is not None:
                escalated = True
                final_action, final_mute_sec = escalation
                action_label = self._describe_action(final_action, final_mute_sec)
                notice_text = (
                    f"{display_user} 因「{reason}」被警告"
                    f"（当前有效警告 {warn_count} 次），"
                    f"已触发阶梯惩罚：{action_label}。"
                )
            else:
                threshold = settings.punishment.warn_threshold
                notice_text = (
                    f"{display_user} 因「{reason}」被警告"
                    f"（当前 {warn_count}/{threshold} 次）。"
                )
        elif action == PunishAction.MUTE:
            dur = _format_duration(final_mute_sec)
            notice_text = f"{display_user} 因「{reason}」被禁言 {dur}。"
        elif action == PunishAction.KICK:
            notice_text = f"{display_user} 因「{reason}」被移出群聊。"
        elif action == PunishAction.BAN:
            notice_text = f"{display_user} 因「{reason}」被封禁并加入黑名单。"
        elif action == PunishAction.DELETE:
            notice_text = f"{display_user} 的消息因「{reason}」已被撤回。"

        if final_action == PunishAction.MUTE:
            actions.append(
                PlannedAction(
                    action_type=ActionType.MUTE,
                    target_user_id=user_id,
                    duration_sec=max(final_mute_sec, 60),
                    reason=reason,
                )
            )
        elif final_action == PunishAction.KICK:
            actions.append(
                PlannedAction(
                    action_type=ActionType.KICK,
                    target_user_id=user_id,
                    reject_future=False,
                    reason=reason,
                )
            )
        elif final_action == PunishAction.BAN:
            await self.repo.add_blacklist(
                group_key, user_id, reason=reason, operator_id=operator_id
            )
            actions.append(
                PlannedAction(
                    action_type=ActionType.BAN,
                    target_user_id=user_id,
                    reject_future=True,
                    reason=reason,
                )
            )

        if settings.punishment.notify_on_punish and notice_text:
            actions.append(
                PlannedAction(
                    action_type=ActionType.SEND_MESSAGE,
                    target_user_id=user_id,
                    text=notice_text,
                    auto_delete_sec=30,
                )
            )

        return ActionPlan(
            module=source,
            reason=reason,
            actions=actions,
            escalated_from_warn=escalated,
            warn_count=warn_count,
        )

    @staticmethod
    def _describe_action(action: PunishAction, mute_sec: int) -> str:
        if action == PunishAction.MUTE:
            return f"禁言 {_format_duration(mute_sec)}"
        if action == PunishAction.KICK:
            return "移出群聊"
        if action == PunishAction.BAN:
            return "封禁拉黑"
        return action.value
