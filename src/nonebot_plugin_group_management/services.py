from typing import Any
from asyncio import Lock
from weakref import WeakValueDictionary
from datetime import datetime, timezone, timedelta

import nonebot
from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_apscheduler import scheduler

from .engine import (
    AIAuditEngine,
    WelcomeEngine,
    AntiSpamEngine,
    AutoReplyEngine,
    JoinAuditEngine,
    BannedWordEngine,
    PunishmentEngine,
    VerificationEngine,
)
from .adapters import AdapterRegistry, ExecutionResult, create_default_registry
from .storage.schemas import (
    ActionPlan,
    ActionType,
    PlannedAction,
    JoinRequestStatus,
)
from .storage.repository import GroupManagementRepository


def find_online_bot(bot_self_id: str | None, adapter_name: str) -> Bot | None:
    try:
        bots = nonebot.get_bots()
    except ValueError:
        return None
    if bot_self_id and bot_self_id in bots:
        return bots[bot_self_id]
    for bot in bots.values():
        if bot.adapter.get_name() == adapter_name:
            return bot
    return None


def schedule_message_auto_delete(
    *,
    bot_self_id: str,
    adapter_name: str,
    group_id: str,
    message_id: str,
    delay_sec: int,
    registry: AdapterRegistry,
) -> None:
    if delay_sec <= 0 or not message_id:
        return
    run_at = datetime.now(timezone.utc) + timedelta(seconds=delay_sec)
    job_id = f"gm_del_{adapter_name}_{group_id}_{message_id}"

    async def _delete_job() -> None:
        bot = find_online_bot(bot_self_id, adapter_name)
        if bot is None:
            return
        executor = registry.get_executor(bot)
        try:
            await executor.delete_message(bot, group_id=group_id, message_id=message_id)
        except Exception as exc:
            logger.debug(f"定时自动撤回失败 ({group_id}/{message_id}): {exc}")

    try:
        scheduler.add_job(
            _delete_job,
            trigger="date",
            run_date=run_at,
            id=job_id,
            replace_existing=True,
        )
    except Exception as exc:
        logger.debug(f"注册定时撤回任务失败: {exc}")


class GroupManagementService:
    """统一业务协调层（供 handlers / commands / scheduler / web 复用）"""

    def __init__(
        self,
        repo: GroupManagementRepository | None = None,
        registry: AdapterRegistry | None = None,
    ) -> None:
        self.repo = repo or GroupManagementRepository()
        self._join_decision_locks: WeakValueDictionary[int, Lock] = (
            WeakValueDictionary()
        )
        self.registry = registry or create_default_registry()
        self.ai_audit = AIAuditEngine(self.repo)
        self.join_audit = JoinAuditEngine(self.repo, ai_audit=self.ai_audit)
        self.verification = VerificationEngine(self.repo)
        self.welcome = WelcomeEngine()
        self.banned_words = BannedWordEngine(self.repo)
        self.anti_spam = AntiSpamEngine()
        self.auto_reply = AutoReplyEngine(self.repo)
        self.punishment = PunishmentEngine(self.repo)

    async def execute_and_log_plan(
        self,
        bot: Bot,
        *,
        group_key: str,
        group_id: str,
        plan: ActionPlan,
        user_id: str | None = None,
        operator_id: str = "system",
        event: Event | None = None,
        event_id: str | None = None,
        msg_id: str | None = None,
        verification_id: int | None = None,
    ) -> list[ExecutionResult]:
        results = await self.registry.execute_plan(
            bot,
            group_id,
            plan,
            event=event,
            event_id=event_id,
            msg_id=msg_id,
        )
        adapter_name = bot.adapter.get_name()
        for action, res in zip(plan.actions, results, strict=False):
            if (
                action.action_type == ActionType.SEND_MESSAGE
                and res.success
                and res.message_id
            ):
                vid = verification_id or action.metadata.get("verification_id")
                if vid:
                    await self.repo.update_verification(
                        int(vid), prompt_message_id=res.message_id
                    )
                if action.auto_delete_sec > 0:
                    schedule_message_auto_delete(
                        bot_self_id=str(bot.self_id),
                        adapter_name=adapter_name,
                        group_id=group_id,
                        message_id=res.message_id,
                        delay_sec=action.auto_delete_sec,
                        registry=self.registry,
                    )

        all_ok = all(r.success or r.degraded for r in results) if results else True
        err_msgs = [r.detail for r in results if not r.success]
        await self.repo.add_audit_log(
            group_key=group_key,
            adapter=adapter_name,
            module=plan.module,
            action=plan.reason or "execute_plan",
            user_id=user_id,
            operator_id=operator_id,
            detail={
                "actions": [a.action_type.value for a in plan.actions],
                "results": [r.model_dump() for r in results],
                "escalated_from_warn": plan.escalated_from_warn,
                "warn_count": plan.warn_count,
            },
            success=all_ok,
            error_message="; ".join(err_msgs) if err_msgs else None,
        )
        return results

    async def trigger_welcome(
        self,
        bot: Bot,
        *,
        group_key: str,
        group_id: str,
        group_name: str,
        user_id: str,
        user_name: str,
        event: Event | None = None,
        event_id: str | None = None,
        msg_id: str | None = None,
    ) -> list[ExecutionResult]:
        settings = await self.repo.get_group_settings(group_key)
        plan = self.welcome.build_welcome_plan(
            group_id=group_id,
            group_name=group_name,
            user_id=user_id,
            user_name=user_name,
            settings=settings,
        )
        if plan is None:
            return []
        return await self.execute_and_log_plan(
            bot,
            group_key=group_key,
            group_id=group_id,
            plan=plan,
            user_id=user_id,
            operator_id="system",
            event=event,
            event_id=event_id,
            msg_id=msg_id,
        )

    async def decide_join_request_by_id(
        self,
        request_id: int,
        *,
        approve: bool,
        operator_id: str,
        reason: str | None = None,
        add_blacklist: bool = False,
        bot: Bot | None = None,
        group_key: str | None = None,
    ) -> tuple[bool, str, dict[str, Any]]:
        if not 0 < request_id < 2**63:
            return False, "无效的入群申请编号", {}
        async with self._join_decision_locks.setdefault(request_id, Lock()):
            return await self._decide_join_request(
                request_id,
                approve=approve,
                operator_id=operator_id,
                reason=reason,
                add_blacklist=add_blacklist,
                bot=bot,
                group_key=group_key,
            )

    async def _decide_join_request(
        self,
        request_id: int,
        *,
        approve: bool,
        operator_id: str,
        reason: str | None,
        add_blacklist: bool,
        bot: Bot | None,
        group_key: str | None,
    ) -> tuple[bool, str, dict[str, Any]]:
        row = await self.repo.get_join_request(request_id)
        if row is None or (
            group_key is not None
            and (
                row.group_key != group_key
                or (bot is not None and row.bot_self_id != bot.self_id)
            )
        ):
            return False, "未找到该入群申请记录", {}
        if row.status != JoinRequestStatus.PENDING.value:
            return False, f"该申请当前状态为 {row.status}，无法重复审批", {}

        target_bot = bot or find_online_bot(row.bot_self_id, row.adapter)
        exec_detail = "已更新本地状态"
        exec_ok = True
        if target_bot is not None:
            action = PlannedAction(
                action_type=ActionType.APPROVE_JOIN
                if approve
                else ActionType.REJECT_JOIN,
                target_user_id=row.user_id,
                request_token=row.request_token,
                sub_type=row.sub_type,
                reason=reason,
                reject_future=add_blacklist,
            )
            res = await self.registry.execute_action(target_bot, row.group_id, action)
            exec_ok = res.success
            exec_detail = res.detail
        else:
            exec_ok = False
            exec_detail = (
                f"未找到在线 Bot ({row.adapter}/{row.bot_self_id})，仅记录本地状态"
            )

        if not approve and add_blacklist:
            await self.repo.add_blacklist(
                row.group_key,
                row.user_id,
                reason=reason or "入群审批拒绝并拉黑",
                operator_id=operator_id,
            )

        new_status = (
            JoinRequestStatus.APPROVED.value
            if approve
            else JoinRequestStatus.REJECTED.value
        )
        updated = await self.repo.update_join_request_status(
            request_id,
            status=new_status,
            decided_by=operator_id,
            decide_reason=reason,
        )
        await self.repo.add_audit_log(
            group_key=row.group_key,
            adapter=row.adapter,
            module="join_audit",
            action="manual_approve" if approve else "manual_reject",
            user_id=row.user_id,
            operator_id=operator_id,
            detail={
                "request_id": request_id,
                "reason": reason,
                "add_blacklist": add_blacklist,
                "exec_detail": exec_detail,
            },
            success=exec_ok,
            error_message=None if exec_ok else exec_detail,
        )
        return (
            exec_ok,
            exec_detail,
            {
                "id": request_id,
                "status": updated.status if updated else new_status,
                "decided_by": operator_id,
            },
        )


_service_instance: GroupManagementService | None = None


def get_service() -> GroupManagementService:
    global _service_instance
    if _service_instance is None:
        _service_instance = GroupManagementService()
    return _service_instance


def set_service(service: GroupManagementService | None) -> None:
    global _service_instance
    _service_instance = service
