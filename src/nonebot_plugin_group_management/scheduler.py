from nonebot import logger
from nonebot_plugin_apscheduler import scheduler

from .config import get_config
from .services import get_service, find_online_bot

_SWEEP_JOB_ID = "gm_verification_timeout_sweep"
_CLEANUP_JOB_ID = "gm_audit_log_cleanup"


async def sweep_expired_verifications() -> int:
    service = get_service()
    outcomes = await service.verification.process_timeouts()
    if not outcomes:
        return 0
    for outcome in outcomes:
        bot = find_online_bot(outcome.bot_self_id, outcome.adapter)
        if bot is None:
            logger.debug(
                f"验证超时处理跳过发送：Bot 离线 "
                f"({outcome.adapter}/{outcome.bot_self_id})"
            )
            await service.repo.add_audit_log(
                group_key=outcome.group_key,
                adapter=outcome.adapter,
                module="verification",
                action="timeout_bot_offline",
                user_id=outcome.user_id,
                operator_id="scheduler",
                success=False,
                error_message="Bot offline during verification timeout",
            )
            continue
        await service.execute_and_log_plan(
            bot,
            group_key=outcome.group_key,
            group_id=outcome.group_id,
            plan=outcome.plan,
            user_id=outcome.user_id,
            operator_id="scheduler",
        )
    return len(outcomes)


async def cleanup_old_audit_logs() -> int:
    retention = get_config().gm_audit_log_retention_days
    deleted = await get_service().repo.purge_old_audit_logs(retention)
    if deleted:
        logger.info(f"已清理 {deleted} 条超过 {retention} 天的审计日志")
    return deleted


def register_scheduler_jobs() -> None:
    cfg = get_config()
    try:
        scheduler.add_job(
            sweep_expired_verifications,
            trigger="interval",
            seconds=cfg.gm_verify_sweep_interval_sec,
            id=_SWEEP_JOB_ID,
            replace_existing=True,
            max_instances=1,
        )
        scheduler.add_job(
            cleanup_old_audit_logs,
            trigger="cron",
            hour=3,
            minute=30,
            id=_CLEANUP_JOB_ID,
            replace_existing=True,
            max_instances=1,
        )
    except Exception as exc:
        logger.warning(f"注册定时任务失败: {exc}")


def remove_scheduler_jobs() -> None:
    for job_id in (_SWEEP_JOB_ID, _CLEANUP_JOB_ID):
        try:
            if scheduler.get_job(job_id) is not None:
                scheduler.remove_job(job_id)
        except Exception:
            pass
