from typing import TYPE_CHECKING

from .banned_words import normalize_text
from ..adapters.base import NormalizedJoinRequest
from ..storage.schemas import (
    QARule,
    MatchMode,
    JoinDecision,
    GroupSettings,
    JoinAuditMode,
    AIJoinAuditResult,
    JoinRequestStatus,
)
from ..storage.repository import GroupManagementRepository

if TYPE_CHECKING:
    from .ai_audit import AIAuditEngine


def _match_qa(rule: QARule, answer: str) -> bool:
    ans_norm = normalize_text(answer, strip_separators=False).strip()
    if not ans_norm:
        return False
    for expected in rule.expected_answers:
        exp_norm = normalize_text(expected, strip_separators=False).strip()
        if not exp_norm:
            continue
        if rule.match_mode == MatchMode.EXACT:
            if ans_norm == exp_norm:
                return True
        elif rule.match_mode == MatchMode.FUZZY:
            if normalize_text(expected, strip_separators=True) in normalize_text(
                answer, strip_separators=True
            ):
                return True
        else:
            if exp_norm in ans_norm:
                return True
    return False


class JoinAuditEngine:
    """统一入群申请预审引擎（关键词 / 问答 / 黑名单 / 等级风控 / AI 审核 / 人工兜底）"""

    def __init__(
        self,
        repo: GroupManagementRepository,
        ai_audit: "AIAuditEngine | None" = None,
    ) -> None:
        self.repo = repo
        self.ai_audit = ai_audit

    async def evaluate_request(
        self,
        req: NormalizedJoinRequest,
        settings: GroupSettings,
    ) -> JoinDecision:
        cfg = settings.join_audit
        is_new_account = (
            cfg.enable_level_check
            and req.user_level is not None
            and req.user_level < cfg.new_account_level_threshold
        )
        verify_info_dict: dict[str, object] = {
            "comment": req.comment,
            "qa_pairs": [{"question": q, "answer": a} for q, a in req.qa_pairs],
            "risk_tips": req.risk_tips,
            "is_bot": req.is_bot,
            "apply_source": req.apply_source,
            "auto_approved_strategy_id": req.auto_approved_strategy_id,
            "user_level": req.user_level,
            "user_bio": req.user_bio,
            "is_new_account": is_new_account,
        }

        combined_answer = " ".join([req.comment, *(a for _, a in req.qa_pairs)]).strip()
        norm_combined = normalize_text(combined_answer, strip_separators=False)
        norm_bio = normalize_text(req.user_bio, strip_separators=False)

        # 0. QQ 官方策略已自动通过：仅记录状态与日志，不重复调用审批接口
        if req.auto_approved_strategy_id is not None:
            row = await self.repo.create_join_request(
                group_key=req.group_key,
                adapter=req.adapter_name,
                bot_self_id=req.bot_self_id,
                group_id=req.group_id,
                user_id=req.user_id,
                username=req.username,
                request_token=req.request_token,
                sub_type=req.sub_type,
                comment=req.comment,
                verify_info=verify_info_dict,
                risk_score=0,
                risk_reasons=[f"平台策略自动通过({req.auto_approved_strategy_id})"],
                status=JoinRequestStatus.AUTO_APPROVED.value,
                decided_by="platform_strategy",
                decide_reason="auto_approved",
            )
            await self.repo.add_audit_log(
                group_key=req.group_key,
                adapter=req.adapter_name,
                module="join_audit",
                action="auto_approved",
                user_id=req.user_id,
                operator_id="platform_strategy",
                detail={
                    "strategy_id": req.auto_approved_strategy_id,
                    "request_id": row.id,
                },
            )
            return JoinDecision(
                request_id=row.id,
                decision="auto_approved",
                risk_score=0,
                risk_reasons=[f"平台策略自动通过({req.auto_approved_strategy_id})"],
            )

        # 1. 本地黑名单直接拒绝
        if await self.repo.is_blacklisted(req.group_key, req.user_id):
            reason = "命中本群黑名单"
            reject_text = cfg.reject_reason_template.format(reason=reason)
            row = await self.repo.create_join_request(
                group_key=req.group_key,
                adapter=req.adapter_name,
                bot_self_id=req.bot_self_id,
                group_id=req.group_id,
                user_id=req.user_id,
                username=req.username,
                request_token=req.request_token,
                sub_type=req.sub_type,
                comment=req.comment,
                verify_info=verify_info_dict,
                risk_score=100,
                risk_reasons=[reason],
                status=JoinRequestStatus.REJECTED.value,
                decided_by="system",
                decide_reason=reject_text,
            )
            return JoinDecision(
                request_id=row.id,
                decision="reject",
                risk_score=100,
                risk_reasons=[reason],
                reject_reason=reject_text,
                add_blacklist=False,
            )

        # 2. 未启用预审时全部转人工队列记录
        if not cfg.enabled:
            row = await self.repo.create_join_request(
                group_key=req.group_key,
                adapter=req.adapter_name,
                bot_self_id=req.bot_self_id,
                group_id=req.group_id,
                user_id=req.user_id,
                username=req.username,
                request_token=req.request_token,
                sub_type=req.sub_type,
                comment=req.comment,
                verify_info=verify_info_dict,
                risk_score=0,
                risk_reasons=["预审未开启，进入待办列表"],
                status=JoinRequestStatus.PENDING.value,
            )
            return JoinDecision(
                request_id=row.id,
                decision="manual",
                risk_score=0,
                risk_reasons=["预审未开启，进入待办列表"],
            )

        risk_score = 0
        risk_reasons: list[str] = []
        keyword_approved = False
        hard_rejected = False

        # Bot 标记
        if req.is_bot and cfg.reject_bots:
            risk_score = max(risk_score, 95)
            risk_reasons.append("检测到机器人账号申请")
            hard_rejected = True

        # 官方风险提示
        if req.risk_tips:
            risk_score += 45
            risk_reasons.append(f"平台风险提示：{req.risk_tips}")

        # 拒绝关键词（覆盖附言、问答与个人签名/Bio）
        for kw in cfg.reject_keywords:
            kw_norm = normalize_text(kw, strip_separators=False).strip()
            if kw_norm and (kw_norm in norm_combined or kw_norm in norm_bio):
                risk_score += 80
                risk_reasons.append(f"命中拒绝关键词「{kw}」")
                hard_rejected = True
                break

        # 空附言
        if cfg.auto_reject_empty_comment and not combined_answer:
            risk_score += 50
            risk_reasons.append("入群附言为空")

        # 账号等级梯度风控（等级越低风险分越高）
        if cfg.enable_level_check and req.user_level is not None:
            lv = req.user_level
            if lv < cfg.very_low_level_threshold:
                risk_score += 45
                risk_reasons.append(
                    f"极低等级新号（Lv.{lv} < {cfg.very_low_level_threshold}）"
                )
            elif lv < cfg.new_account_level_threshold:
                risk_score += 30
                risk_reasons.append(
                    f"低等级新号（Lv.{lv} < {cfg.new_account_level_threshold}）"
                )
            elif lv < 16:
                risk_score += 15
                risk_reasons.append(f"较新账号（Lv.{lv} < 16）")
            elif lv >= cfg.veteran_level_threshold and not hard_rejected:
                risk_score = max(0, risk_score - 10)
                risk_reasons.append(
                    f"高活跃老号信誉加分(Lv.{lv} >= {cfg.veteran_level_threshold}, -10)"
                )

        # 近期高频被拒申请
        recent_rejects = await self.repo.count_recent_rejections(
            req.group_key, req.user_id, within_minutes=10
        )
        if recent_rejects >= 2:
            risk_score += 35
            risk_reasons.append(f"10分钟内已被拒绝 {recent_rejects} 次")

        # 问答核验
        if cfg.qa_rules:
            qa_passed = False
            for rule in cfg.qa_rules:
                candidate = combined_answer
                for q, a in req.qa_pairs:
                    if rule.question and rule.question in q:
                        candidate = a
                        break
                if _match_qa(rule, candidate):
                    qa_passed = True
                    break
            if qa_passed:
                keyword_approved = True
                risk_reasons.append("通过入群问答核验")
            else:
                risk_score += 45
                risk_reasons.append("未命中入群问答标准答案")

        # 放行关键词
        if not keyword_approved and cfg.accept_keywords:
            for kw in cfg.accept_keywords:
                kw_norm = normalize_text(kw, strip_separators=False).strip()
                if kw_norm and kw_norm in norm_combined:
                    keyword_approved = True
                    risk_reasons.append(f"命中放行暗号「{kw}」")
                    break

        # AI 融合审核（已命中硬性拒绝或已达自动拒绝阈值时跳过以节省 Token）
        ai_force_manual = False
        ai_fallback_res: AIJoinAuditResult | None = None
        if (
            self.ai_audit is not None
            and settings.ai.enabled
            and settings.ai.join_audit_enabled
            and not hard_rejected
            and risk_score < cfg.risk_auto_reject_score
        ):
            ai_res = await self.ai_audit.audit_join_request(req, settings)
            verify_info_dict["ai_audit"] = ai_res.model_dump()
            if ai_res.fallback:
                ai_fallback_res = ai_res
            else:
                risk_score = max(risk_score, ai_res.risk_score)
                if ai_res.prompt_injection_detected:
                    risk_reasons.append("AI检测到提示词注入企图")
                if ai_res.reason:
                    risk_reasons.append(f"AI审核：{ai_res.reason}")
                if ai_res.decision == "reject":
                    risk_score = max(risk_score, cfg.risk_auto_reject_score)
                elif ai_res.decision == "manual":
                    ai_force_manual = True

        risk_score = min(max(risk_score, 0), 100)

        # 决策判定
        if cfg.mode == JoinAuditMode.MANUAL:
            decision = "manual"
        elif risk_score >= cfg.risk_auto_reject_score:
            decision = "reject"
        elif ai_force_manual:
            decision = "manual"
        elif keyword_approved and risk_score < cfg.risk_manual_score:
            decision = "approve"
        elif risk_score >= cfg.risk_manual_score:
            decision = "manual"
        elif cfg.accept_keywords or cfg.qa_rules:
            # 配置了暗号或问答但未命中时，按人工兜底
            decision = "manual"
            if "未命中放行暗号" not in " ".join(risk_reasons) and not any(
                "未命中入群问答" in r for r in risk_reasons
            ):
                risk_reasons.append("未命中放行暗号，转人工审核")
        else:
            decision = "approve"

        status_map = {
            "approve": JoinRequestStatus.APPROVED.value,
            "reject": JoinRequestStatus.REJECTED.value,
            "manual": JoinRequestStatus.PENDING.value,
        }
        reject_reason = None
        if decision == "reject":
            summary = "；".join(risk_reasons) or "风控评分过高"
            reject_reason = cfg.reject_reason_template.format(reason=summary)

        row = await self.repo.create_join_request(
            group_key=req.group_key,
            adapter=req.adapter_name,
            bot_self_id=req.bot_self_id,
            group_id=req.group_id,
            user_id=req.user_id,
            username=req.username,
            request_token=req.request_token,
            sub_type=req.sub_type,
            comment=req.comment,
            verify_info=verify_info_dict,
            risk_score=risk_score,
            risk_reasons=risk_reasons,
            status=status_map[decision],
            decided_by="system" if decision != "manual" else None,
            decide_reason=reject_reason
            if decision == "reject"
            else ("风控通过自动同意" if decision == "approve" else None),
        )
        if ai_fallback_res is not None:
            await self.repo.add_audit_log(
                group_key=req.group_key,
                adapter=req.adapter_name,
                module="join_audit",
                action="ai_fallback",
                user_id=req.user_id,
                operator_id="system",
                detail={
                    "request_id": row.id,
                    "reason": ai_fallback_res.reason,
                    "provider_name": ai_fallback_res.provider_name,
                    "model": ai_fallback_res.model,
                },
                success=False,
                error_message=ai_fallback_res.reason,
            )
        return JoinDecision(
            request_id=row.id,
            decision=decision,
            risk_score=risk_score,
            risk_reasons=risk_reasons,
            reject_reason=reject_reason,
            add_blacklist=False,
        )
