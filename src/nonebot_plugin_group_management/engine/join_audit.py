from .banned_words import normalize_text
from ..adapters.base import NormalizedJoinRequest
from ..storage.schemas import (
    QARule,
    MatchMode,
    JoinDecision,
    GroupSettings,
    JoinAuditMode,
    JoinRequestStatus,
)
from ..storage.repository import GroupManagementRepository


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
    """统一入群申请预审引擎（关键词 / 问答 / 黑名单 / 风控评分 / 人工兜底）"""

    def __init__(self, repo: GroupManagementRepository) -> None:
        self.repo = repo

    async def evaluate_request(
        self,
        req: NormalizedJoinRequest,
        settings: GroupSettings,
    ) -> JoinDecision:
        cfg = settings.join_audit
        verify_info_dict = {
            "comment": req.comment,
            "qa_pairs": [{"question": q, "answer": a} for q, a in req.qa_pairs],
            "risk_tips": req.risk_tips,
            "is_bot": req.is_bot,
            "apply_source": req.apply_source,
            "auto_approved_strategy_id": req.auto_approved_strategy_id,
        }

        combined_answer = " ".join([req.comment, *(a for _, a in req.qa_pairs)]).strip()
        norm_combined = normalize_text(combined_answer, strip_separators=False)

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

        # Bot 标记
        if req.is_bot and cfg.reject_bots:
            risk_score = max(risk_score, 95)
            risk_reasons.append("检测到机器人账号申请")

        # 官方风险提示
        if req.risk_tips:
            risk_score += 45
            risk_reasons.append(f"平台风险提示：{req.risk_tips}")

        # 拒绝关键词
        for kw in cfg.reject_keywords:
            kw_norm = normalize_text(kw, strip_separators=False).strip()
            if kw_norm and kw_norm in norm_combined:
                risk_score += 80
                risk_reasons.append(f"命中拒绝关键词「{kw}」")
                break

        # 空附言
        if cfg.auto_reject_empty_comment and not combined_answer:
            risk_score += 50
            risk_reasons.append("入群附言为空")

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

        risk_score = min(max(risk_score, 0), 100)

        # 决策判定
        if cfg.mode == JoinAuditMode.MANUAL:
            decision = "manual"
        elif risk_score >= cfg.risk_auto_reject_score:
            decision = "reject"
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
        return JoinDecision(
            request_id=row.id,
            decision=decision,
            risk_score=risk_score,
            risk_reasons=risk_reasons,
            reject_reason=reject_reason,
            add_blacklist=False,
        )
