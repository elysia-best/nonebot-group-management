import time
from typing import Any

import openai
from nonebot import logger

from .ai_prompts import (
    _clamp_action,
    build_join_audit_messages,
    parse_and_guard_join_result,
    build_message_audit_messages,
    parse_and_guard_message_result,
)
from ..adapters.base import NormalizedJoinRequest
from ..context.models import UnifiedContext
from ..storage.schemas import (
    PunishAction,
    GroupSettings,
    ViolationResult,
    AIJoinAuditResult,
)
from ..storage.repository import GroupManagementRepository


class AIAuditEngine:
    """基于 OpenAI ChatCompletion 的 AI 入群审核与群消息审核引擎"""

    def __init__(self, repo: GroupManagementRepository) -> None:
        self.repo = repo

    async def _resolve_provider(self, settings: GroupSettings) -> Any | None:
        if settings.ai.provider_id is not None:
            provider = await self.repo.get_ai_provider(settings.ai.provider_id)
            if provider is not None and provider.enabled:
                return provider
            return None
        return await self.repo.get_default_ai_provider()

    @staticmethod
    def _create_client(provider: Any) -> openai.AsyncOpenAI:
        return openai.AsyncOpenAI(
            api_key=provider.api_key or "ollama",
            base_url=provider.base_url,
            timeout=provider.timeout_sec,
        )

    async def audit_join_request(
        self,
        req: NormalizedJoinRequest,
        settings: GroupSettings,
    ) -> AIJoinAuditResult:
        provider = await self._resolve_provider(settings)
        if provider is None:
            reason = "未配置可用的 AI 提供商，已降级为规则审核"
            logger.warning(f"[{req.group_key}] {reason}")
            return AIJoinAuditResult(
                risk_score=0,
                decision="manual",
                reason=reason,
                fallback=True,
            )

        messages = build_join_audit_messages(req, settings)
        try:
            client = self._create_client(provider)
            resp = await client.chat.completions.create(
                model=provider.model,
                messages=messages,  # type: ignore[arg-type]
                temperature=provider.temperature,
                max_tokens=provider.max_tokens,
            )
            content = resp.choices[0].message.content or ""
            result = parse_and_guard_join_result(content, settings)
            return result.model_copy(
                update={
                    "provider_name": provider.name,
                    "model": provider.model,
                    "fallback": False,
                }
            )
        except Exception as exc:
            logger.warning(
                f"[{req.group_key}] AI 入群审核异常，已安全降级为规则审核: {exc}"
            )
            return AIJoinAuditResult(
                risk_score=0,
                decision="manual",
                reason=f"AI 审核降级: {exc}",
                provider_name=provider.name,
                model=provider.model,
                fallback=True,
            )

    async def audit_message(
        self,
        ctx: UnifiedContext,
        settings: GroupSettings,
    ) -> ViolationResult | None:
        provider = await self._resolve_provider(settings)
        if provider is None:
            reason = "未配置可用的 AI 提供商，已安全放行"
            logger.warning(f"[{ctx.group_key}] AI 消息审核跳过：{reason}")
            await self.repo.add_audit_log(
                group_key=ctx.group_key,
                adapter=ctx.adapter_name,
                module="ai_moderation",
                action="ai_fallback",
                user_id=ctx.user_id,
                operator_id="system",
                detail={"reason": reason},
                success=False,
                error_message=reason,
            )
            return None

        messages = build_message_audit_messages(ctx, settings)
        try:
            client = self._create_client(provider)
            resp = await client.chat.completions.create(
                model=provider.model,
                messages=messages,  # type: ignore[arg-type]
                temperature=provider.temperature,
                max_tokens=provider.max_tokens,
            )
            content = resp.choices[0].message.content or ""
            res = parse_and_guard_message_result(content, settings)
        except Exception as exc:
            logger.warning(
                f"[{ctx.group_key}] AI 消息审核异常，已安全放行: {exc}"
            )
            await self.repo.add_audit_log(
                group_key=ctx.group_key,
                adapter=ctx.adapter_name,
                module="ai_moderation",
                action="ai_fallback",
                user_id=ctx.user_id,
                operator_id="system",
                detail={
                    "reason": f"AI 审核降级: {exc}",
                    "provider_name": provider.name,
                    "model": provider.model,
                },
                success=False,
                error_message=str(exc),
            )
            return None

        if (
            not res.violation
            or res.risk_score < settings.ai.message_violation_threshold
        ):
            return None

        raw_action = (
            res.suggested_action
            if res.suggested_action != PunishAction.NONE
            else settings.ai.message_default_action
        )
        action = _clamp_action(raw_action, settings.ai.max_auto_action)
        delete_message = (
            settings.ai.delete_violation_message
            and settings.ai.max_auto_action != PunishAction.NONE
        )
        return ViolationResult(
            source="ai_moderation",
            reason=res.reason or "AI 判定消息违规",
            matched_text=ctx.plain_text[:100],
            action=action,
            delete_message=delete_message,
            mute_duration_sec=settings.ai.mute_duration_sec,
        )

    async def test_provider(self, provider: Any) -> dict[str, Any]:
        started = time.monotonic()
        try:
            client = self._create_client(provider)
            resp = await client.chat.completions.create(
                model=provider.model,
                messages=[{"role": "user", "content": "Reply with OK"}],
                max_tokens=16,
                temperature=0.0,
            )
            latency_ms = int((time.monotonic() - started) * 1000)
            reply = (resp.choices[0].message.content or "").strip()
            return {
                "ok": True,
                "latency_ms": max(latency_ms, 0),
                "model": provider.model,
                "reply": reply,
                "error": None,
            }
        except Exception as exc:
            latency_ms = int((time.monotonic() - started) * 1000)
            return {
                "ok": False,
                "latency_ms": max(latency_ms, 0),
                "model": provider.model,
                "reply": None,
                "error": str(exc),
            }
