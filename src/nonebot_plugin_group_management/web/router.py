import json
from typing import Any
from pathlib import Path

import nonebot
from fastapi import Query, Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from .auth import require_admin, verify_password, create_access_token
from ..config import get_config
from .schemas import (
    LoginRequest,
    LoginResponse,
    AutoReplyCreate,
    AutoReplyUpdate,
    BlacklistCreate,
    AIProviderCreate,
    AIProviderUpdate,
    BannedWordCreate,
    BannedWordUpdate,
    JoinRejectRequest,
    GroupSettingsUpdate,
    BannedWordBatchCreate,
)
from ..context import make_group_key
from ..services import get_service
from ..engine.ai_prompts import (
    JOIN_AUDIT_SYSTEM_PROMPT,
    MESSAGE_AUDIT_SYSTEM_PROMPT,
)

STATIC_DIR = Path(__file__).parent / "static"


def _iso(dt: Any) -> str | None:
    return dt.isoformat() if dt is not None else None


def _mask_api_key(api_key: str) -> tuple[str, bool]:
    if not api_key:
        return "", False
    if len(api_key) <= 8:
        return "****", True
    return f"{api_key[:3]}****{api_key[-4:]}", True


def _serialize_ai_provider(row: Any) -> dict[str, Any]:
    masked, has_key = _mask_api_key(row.api_key or "")
    return {
        "id": row.id,
        "name": row.name,
        "base_url": row.base_url,
        "api_key_masked": masked,
        "has_api_key": has_key,
        "model": row.model,
        "timeout_sec": row.timeout_sec,
        "temperature": row.temperature,
        "max_tokens": row.max_tokens,
        "enabled": row.enabled,
        "is_default": row.is_default,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _serialize_banned_word(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "group_key": row.group_key,
        "pattern": row.pattern,
        "match_mode": row.match_mode,
        "action_override": row.action_override,
        "mute_duration_sec": row.mute_duration_sec,
        "severity": row.severity,
        "enabled": row.enabled,
        "created_by": row.created_by,
        "created_at": _iso(row.created_at),
    }


def _serialize_auto_reply(row: Any) -> dict[str, Any]:
    try:
        triggers = json.loads(row.triggers_json or "[]")
    except json.JSONDecodeError:
        triggers = []
    return {
        "id": row.id,
        "group_key": row.group_key,
        "name": row.name,
        "triggers": triggers,
        "match_mode": row.match_mode,
        "reply_template": row.reply_template,
        "priority": row.priority,
        "cooldown_sec": row.cooldown_sec,
        "delete_trigger": row.delete_trigger,
        "auto_delete_sec": row.auto_delete_sec,
        "enabled": row.enabled,
        "created_at": _iso(row.created_at),
    }


def _serialize_join_request(row: Any) -> dict[str, Any]:
    try:
        verify_info = json.loads(row.verify_info_json or "{}")
    except json.JSONDecodeError:
        verify_info = {}
    try:
        risk_reasons = json.loads(row.risk_reasons_json or "[]")
    except json.JSONDecodeError:
        risk_reasons = []
    return {
        "id": row.id,
        "group_key": row.group_key,
        "adapter": row.adapter,
        "bot_self_id": row.bot_self_id,
        "group_id": row.group_id,
        "user_id": row.user_id,
        "username": row.username,
        "sub_type": row.sub_type,
        "comment": row.comment,
        "verify_info": verify_info,
        "risk_score": row.risk_score,
        "risk_reasons": risk_reasons,
        "status": row.status,
        "decided_by": row.decided_by,
        "decide_reason": row.decide_reason,
        "created_at": _iso(row.created_at),
        "decided_at": _iso(row.decided_at),
    }


def _serialize_warning(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "group_key": row.group_key,
        "user_id": row.user_id,
        "reason": row.reason,
        "source": row.source,
        "operator_id": row.operator_id,
        "expires_at": _iso(row.expires_at),
        "revoked": row.revoked,
        "created_at": _iso(row.created_at),
    }


def _serialize_audit_log(row: Any) -> dict[str, Any]:
    try:
        detail = json.loads(row.detail_json or "{}")
    except json.JSONDecodeError:
        detail = {}
    return {
        "id": row.id,
        "group_key": row.group_key,
        "adapter": row.adapter,
        "module": row.module,
        "action": row.action,
        "user_id": row.user_id,
        "operator_id": row.operator_id,
        "detail": detail,
        "success": row.success,
        "error_message": row.error_message,
        "created_at": _iso(row.created_at),
    }


def create_web_app() -> FastAPI:
    cfg = get_config()
    app = FastAPI(
        title="NoneBot2 Group Management Admin",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )

    if cfg.gm_web_cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.gm_web_cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.get("/api/v1/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/v1/auth/login", response_model=LoginResponse)
    async def login(body: LoginRequest) -> LoginResponse:
        if not verify_password(body.username, body.password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="用户名或密码错误",
            )
        token, exp = create_access_token(body.username)
        return LoginResponse(
            access_token=token,
            expires_at=exp,
            username=body.username,
        )

    @app.get("/api/v1/auth/me")
    async def auth_me(username: str = Depends(require_admin)) -> dict[str, str]:
        return {"username": username}

    @app.get("/api/v1/overview")
    async def overview(_: str = Depends(require_admin)) -> dict[str, Any]:
        service = get_service()
        stats = await service.repo.get_overview_stats()
        try:
            bots_map = nonebot.get_bots()
        except ValueError:
            bots_map = {}
        bots_info = [
            {
                "self_id": str(b.self_id),
                "adapter": b.adapter.get_name(),
                "capabilities": service.registry.get_executor(
                    b
                ).capabilities.model_dump(),
            }
            for b in bots_map.values()
        ]
        recent_logs, _total = await service.repo.list_audit_logs(page=1, page_size=12)
        return {
            "stats": stats,
            "bots": bots_info,
            "adapters": service.registry.describe_all_capabilities(),
            "recent_logs": [_serialize_audit_log(r) for r in recent_logs],
        }

    # ---------- Groups ----------

    @app.get("/api/v1/groups")
    async def list_groups(_: str = Depends(require_admin)) -> dict[str, Any]:
        rows = await get_service().repo.list_groups()
        return {
            "items": [
                {
                    "group_key": r.group_key,
                    "adapter": r.adapter,
                    "group_id": r.group_id,
                    "group_name": r.group_name,
                    "settings": s.model_dump(),
                    "updated_at": _iso(r.updated_at),
                }
                for r, s in rows
            ]
        }

    @app.post("/api/v1/groups/sync")
    async def sync_groups(admin: str = Depends(require_admin)) -> dict[str, Any]:
        service = get_service()
        try:
            bots = list(nonebot.get_bots().values())
        except ValueError:
            bots = []
        synced = 0
        for bot in bots:
            executor = service.registry.get_executor(bot)
            groups = await executor.list_groups(bot)
            adapter_name = bot.adapter.get_name()
            for g in groups:
                gid = str(g["group_id"])
                gname = str(g.get("group_name") or "")
                await service.repo.upsert_group_meta(
                    group_key=make_group_key(adapter_name, gid),
                    adapter=adapter_name,
                    group_id=gid,
                    group_name=gname,
                )
                synced += 1
        await service.repo.add_audit_log(
            group_key="*",
            adapter="web",
            module="config",
            action="sync_groups",
            operator_id=admin,
            detail={"synced": synced},
        )
        return {"synced": synced}

    @app.get("/api/v1/groups/{group_key:path}/banned-words")
    async def get_banned_words(
        group_key: str,
        include_global: bool = Query(default=False),
        _: str = Depends(require_admin),
    ) -> dict[str, Any]:
        rows = await get_service().repo.list_banned_words(
            group_key, include_global=include_global
        )
        return {"items": [_serialize_banned_word(r) for r in rows]}

    @app.post("/api/v1/groups/{group_key:path}/banned-words")
    async def create_banned_word(
        group_key: str,
        body: BannedWordCreate,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        repo = get_service().repo
        row = await repo.add_banned_word(
            group_key=group_key,
            pattern=body.pattern,
            match_mode=body.match_mode.value,
            action_override=body.action_override.value
            if body.action_override
            else None,
            mute_duration_sec=body.mute_duration_sec,
            severity=body.severity,
            enabled=body.enabled,
            created_by=admin,
        )
        await repo.add_audit_log(
            group_key=group_key,
            adapter="web",
            module="config",
            action="add_banned_word",
            operator_id=admin,
            detail={"rule_id": row.id, "pattern": row.pattern},
        )
        return _serialize_banned_word(row)

    @app.post("/api/v1/groups/{group_key:path}/banned-words/batch")
    async def batch_create_banned_words(
        group_key: str,
        body: BannedWordBatchCreate,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        repo = get_service().repo
        rows = await repo.batch_add_banned_words(
            group_key=group_key,
            patterns=body.patterns,
            match_mode=body.match_mode.value,
            action_override=body.action_override.value
            if body.action_override
            else None,
            mute_duration_sec=body.mute_duration_sec,
            severity=body.severity,
            created_by=admin,
        )
        await repo.add_audit_log(
            group_key=group_key,
            adapter="web",
            module="config",
            action="batch_add_banned_words",
            operator_id=admin,
            detail={"count": len(rows)},
        )
        return {
            "created": len(rows),
            "items": [_serialize_banned_word(r) for r in rows],
        }

    @app.put("/api/v1/banned-words/{rule_id}")
    async def update_banned_word(
        rule_id: int,
        body: BannedWordUpdate,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        fields = body.model_dump(exclude_unset=True)
        if "match_mode" in fields and fields["match_mode"] is not None:
            fields["match_mode"] = fields["match_mode"].value
        if "action_override" in fields and fields["action_override"] is not None:
            fields["action_override"] = fields["action_override"].value
        row = await get_service().repo.update_banned_word(rule_id, **fields)
        if row is None:
            raise HTTPException(status_code=404, detail="违禁词规则不存在")
        await get_service().repo.add_audit_log(
            group_key=row.group_key,
            adapter="web",
            module="config",
            action="update_banned_word",
            operator_id=admin,
            detail={"rule_id": rule_id},
        )
        return _serialize_banned_word(row)

    @app.delete("/api/v1/banned-words/{rule_id}")
    async def delete_banned_word(
        rule_id: int,
        admin: str = Depends(require_admin),
    ) -> dict[str, bool]:
        ok = await get_service().repo.delete_banned_word(rule_id)
        if not ok:
            raise HTTPException(status_code=404, detail="违禁词规则不存在")
        await get_service().repo.add_audit_log(
            group_key="*",
            adapter="web",
            module="config",
            action="delete_banned_word",
            operator_id=admin,
            detail={"rule_id": rule_id},
        )
        return {"deleted": True}

    # ---------- Auto Replies ----------

    @app.get("/api/v1/groups/{group_key:path}/auto-replies")
    async def get_auto_replies(
        group_key: str,
        include_global: bool = Query(default=False),
        _: str = Depends(require_admin),
    ) -> dict[str, Any]:
        rows = await get_service().repo.list_auto_replies(
            group_key, include_global=include_global
        )
        return {"items": [_serialize_auto_reply(r) for r in rows]}

    @app.post("/api/v1/groups/{group_key:path}/auto-replies")
    async def create_auto_reply(
        group_key: str,
        body: AutoReplyCreate,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        repo = get_service().repo
        row = await repo.add_auto_reply(
            group_key=group_key,
            name=body.name,
            triggers=body.triggers,
            reply_template=body.reply_template,
            match_mode=body.match_mode.value,
            priority=body.priority,
            cooldown_sec=body.cooldown_sec,
            delete_trigger=body.delete_trigger,
            auto_delete_sec=body.auto_delete_sec,
            enabled=body.enabled,
        )
        await repo.add_audit_log(
            group_key=group_key,
            adapter="web",
            module="config",
            action="add_auto_reply",
            operator_id=admin,
            detail={"rule_id": row.id, "name": row.name},
        )
        return _serialize_auto_reply(row)

    @app.put("/api/v1/auto-replies/{rule_id}")
    async def update_auto_reply(
        rule_id: int,
        body: AutoReplyUpdate,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        fields = body.model_dump(exclude_unset=True)
        if "match_mode" in fields and fields["match_mode"] is not None:
            fields["match_mode"] = fields["match_mode"].value
        row = await get_service().repo.update_auto_reply(rule_id, **fields)
        if row is None:
            raise HTTPException(status_code=404, detail="自动回复规则不存在")
        await get_service().repo.add_audit_log(
            group_key=row.group_key,
            adapter="web",
            module="config",
            action="update_auto_reply",
            operator_id=admin,
            detail={"rule_id": rule_id},
        )
        return _serialize_auto_reply(row)

    @app.delete("/api/v1/auto-replies/{rule_id}")
    async def delete_auto_reply(
        rule_id: int,
        admin: str = Depends(require_admin),
    ) -> dict[str, bool]:
        ok = await get_service().repo.delete_auto_reply(rule_id)
        if not ok:
            raise HTTPException(status_code=404, detail="自动回复规则不存在")
        await get_service().repo.add_audit_log(
            group_key="*",
            adapter="web",
            module="config",
            action="delete_auto_reply",
            operator_id=admin,
            detail={"rule_id": rule_id},
        )
        return {"deleted": True}

    # ---------- Blacklist ----------

    @app.get("/api/v1/groups/{group_key:path}/blacklist")
    async def list_blacklist(
        group_key: str,
        _: str = Depends(require_admin),
    ) -> dict[str, Any]:
        rows = await get_service().repo.list_blacklist(group_key)
        return {
            "items": [
                {
                    "id": r.id,
                    "group_key": r.group_key,
                    "user_id": r.user_id,
                    "reason": r.reason,
                    "operator_id": r.operator_id,
                    "created_at": _iso(r.created_at),
                }
                for r in rows
            ]
        }

    @app.post("/api/v1/groups/{group_key:path}/blacklist")
    async def add_blacklist(
        group_key: str,
        body: BlacklistCreate,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        row = await get_service().repo.add_blacklist(
            group_key, body.user_id.strip(), reason=body.reason, operator_id=admin
        )
        await get_service().repo.add_audit_log(
            group_key=group_key,
            adapter="web",
            module="punishment",
            action="add_blacklist",
            user_id=row.user_id,
            operator_id=admin,
            detail={"reason": row.reason},
        )
        return {
            "id": row.id,
            "group_key": row.group_key,
            "user_id": row.user_id,
            "reason": row.reason,
            "operator_id": row.operator_id,
            "created_at": _iso(row.created_at),
        }

    @app.delete("/api/v1/groups/{group_key:path}/blacklist/{user_id}")
    async def remove_blacklist(
        group_key: str,
        user_id: str,
        admin: str = Depends(require_admin),
    ) -> dict[str, bool]:
        ok = await get_service().repo.remove_blacklist(group_key, user_id)
        if not ok:
            raise HTTPException(status_code=404, detail="黑名单记录不存在")
        await get_service().repo.add_audit_log(
            group_key=group_key,
            adapter="web",
            module="punishment",
            action="remove_blacklist",
            user_id=user_id,
            operator_id=admin,
        )
        return {"deleted": True}

    # ---------- Group Detail & Settings (after sub-routes) ----------

    @app.put("/api/v1/groups/{group_key:path}/settings")
    async def update_group_settings(
        group_key: str,
        body: GroupSettingsUpdate,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        repo = get_service().repo
        row, settings = await repo.update_group_settings(
            group_key, body.settings, group_name=body.group_name
        )
        await repo.add_audit_log(
            group_key=group_key,
            adapter=row.adapter,
            module="config",
            action="update_settings",
            operator_id=admin,
        )
        return {
            "group_key": row.group_key,
            "adapter": row.adapter,
            "group_id": row.group_id,
            "group_name": row.group_name,
            "settings": settings.model_dump(),
            "updated_at": _iso(row.updated_at),
        }

    @app.get("/api/v1/groups/{group_key:path}")
    async def get_group(
        group_key: str,
        _: str = Depends(require_admin),
    ) -> dict[str, Any]:
        row, settings = await get_service().repo.get_or_create_group(group_key)
        stats_24h = await get_service().repo.get_group_stats_24h(group_key)
        caps = (
            get_service().registry.get_executor(row.adapter).capabilities.model_dump()
        )
        return {
            "group_key": row.group_key,
            "adapter": row.adapter,
            "group_id": row.group_id,
            "group_name": row.group_name,
            "settings": settings.model_dump(),
            "capabilities": caps,
            "stats_24h": stats_24h,
            "updated_at": _iso(row.updated_at),
        }

    # ---------- Join Requests ----------

    @app.get("/api/v1/join-requests")
    async def list_join_requests(
        group_key: str | None = Query(default=None),
        req_status: str | None = Query(default=None, alias="status"),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
        _: str = Depends(require_admin),
    ) -> dict[str, Any]:
        rows, total = await get_service().repo.list_join_requests(
            group_key=group_key,
            status=req_status,
            page=page,
            page_size=page_size,
        )
        return {
            "items": [_serialize_join_request(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    @app.post("/api/v1/join-requests/{req_id}/approve")
    async def approve_join_request(
        req_id: int,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        ok, detail, data = await get_service().decide_join_request_by_id(
            req_id, approve=True, operator_id=admin
        )
        if not data:
            raise HTTPException(status_code=400, detail=detail)
        return {"ok": ok, "detail": detail, "request": data}

    @app.post("/api/v1/join-requests/{req_id}/reject")
    async def reject_join_request(
        req_id: int,
        body: JoinRejectRequest,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        ok, detail, data = await get_service().decide_join_request_by_id(
            req_id,
            approve=False,
            operator_id=admin,
            reason=body.reason,
            add_blacklist=body.add_blacklist,
        )
        if not data:
            raise HTTPException(status_code=400, detail=detail)
        return {"ok": ok, "detail": detail, "request": data}

    # ---------- Warnings ----------

    @app.get("/api/v1/warnings")
    async def list_warnings(
        group_key: str | None = Query(default=None),
        user_id: str | None = Query(default=None),
        active_only: bool = Query(default=False),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
        _: str = Depends(require_admin),
    ) -> dict[str, Any]:
        rows, total = await get_service().repo.list_warnings(
            group_key=group_key,
            user_id=user_id,
            active_only=active_only,
            page=page,
            page_size=page_size,
        )
        return {
            "items": [_serialize_warning(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    @app.post("/api/v1/warnings/{warn_id}/revoke")
    async def revoke_warning(
        warn_id: int,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        row = await get_service().repo.revoke_warning(warn_id)
        if row is None:
            raise HTTPException(status_code=404, detail="警告记录不存在")
        await get_service().repo.add_audit_log(
            group_key=row.group_key,
            adapter="web",
            module="punishment",
            action="revoke_warning",
            user_id=row.user_id,
            operator_id=admin,
            detail={"warn_id": warn_id},
        )
        return _serialize_warning(row)

    # ---------- AI Providers & Prompts ----------

    @app.get("/api/v1/ai/providers")
    async def list_ai_providers(
        _: str = Depends(require_admin),
    ) -> dict[str, Any]:
        rows = await get_service().repo.list_ai_providers()
        return {"items": [_serialize_ai_provider(r) for r in rows]}

    @app.post("/api/v1/ai/providers")
    async def create_ai_provider(
        body: AIProviderCreate,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        repo = get_service().repo
        row = await repo.create_ai_provider(
            name=body.name,
            base_url=body.base_url,
            api_key=body.api_key,
            model=body.model,
            timeout_sec=body.timeout_sec,
            temperature=body.temperature,
            max_tokens=body.max_tokens,
            enabled=body.enabled,
            is_default=body.is_default,
        )
        await repo.add_audit_log(
            group_key="global",
            adapter="web",
            module="ai_config",
            action="create_ai_provider",
            operator_id=admin,
            detail={
                "provider_id": row.id,
                "name": row.name,
                "base_url": row.base_url,
                "model": row.model,
                "is_default": row.is_default,
            },
        )
        return _serialize_ai_provider(row)

    @app.put("/api/v1/ai/providers/{provider_id}")
    async def update_ai_provider(
        provider_id: int,
        body: AIProviderUpdate,
        admin: str = Depends(require_admin),
    ) -> dict[str, Any]:
        repo = get_service().repo
        fields = body.model_dump(exclude_unset=True)
        row = await repo.update_ai_provider(provider_id, **fields)
        if row is None:
            raise HTTPException(status_code=404, detail="AI 提供商不存在")
        await repo.add_audit_log(
            group_key="global",
            adapter="web",
            module="ai_config",
            action="update_ai_provider",
            operator_id=admin,
            detail={
                "provider_id": row.id,
                "name": row.name,
                "base_url": row.base_url,
                "model": row.model,
                "is_default": row.is_default,
                "updated_fields": [k for k in fields if k != "api_key"],
            },
        )
        return _serialize_ai_provider(row)

    @app.delete("/api/v1/ai/providers/{provider_id}")
    async def delete_ai_provider(
        provider_id: int,
        admin: str = Depends(require_admin),
    ) -> dict[str, bool]:
        repo = get_service().repo
        ok = await repo.delete_ai_provider(provider_id)
        if not ok:
            raise HTTPException(status_code=404, detail="AI 提供商不存在")
        await repo.add_audit_log(
            group_key="global",
            adapter="web",
            module="ai_config",
            action="delete_ai_provider",
            operator_id=admin,
            detail={"provider_id": provider_id},
        )
        return {"deleted": True}

    @app.post("/api/v1/ai/providers/{provider_id}/test")
    async def run_ai_provider_test(
        provider_id: int,
        _: str = Depends(require_admin),
    ) -> dict[str, Any]:
        svc = get_service()
        row = await svc.repo.get_ai_provider(provider_id)
        if row is None:
            raise HTTPException(status_code=404, detail="AI 提供商不存在")
        return await svc.ai_audit.test_provider(row)

    @app.get("/api/v1/ai/prompts")
    async def get_ai_prompts(
        _: str = Depends(require_admin),
    ) -> dict[str, str]:
        return {
            "join_audit_system_prompt": JOIN_AUDIT_SYSTEM_PROMPT,
            "message_audit_system_prompt": MESSAGE_AUDIT_SYSTEM_PROMPT,
        }

    # ---------- Audit Logs ----------

    @app.get("/api/v1/audit-logs")
    async def list_audit_logs(
        group_key: str | None = Query(default=None),
        module: str | None = Query(default=None),
        action: str | None = Query(default=None),
        user_id: str | None = Query(default=None),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
        _: str = Depends(require_admin),
    ) -> dict[str, Any]:
        rows, total = await get_service().repo.list_audit_logs(
            group_key=group_key,
            module=module,
            action=action,
            user_id=user_id,
            page=page,
            page_size=page_size,
        )
        return {
            "items": [_serialize_audit_log(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    # ---------- Static SPA Hosting ----------

    assets_dir = STATIC_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="gm_assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = (STATIC_DIR / full_path).resolve()
        if (
            full_path
            and STATIC_DIR.exists()
            and candidate.is_file()
            and STATIC_DIR.resolve() in candidate.parents
        ):
            return FileResponse(candidate)
        index_file = STATIC_DIR / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
        return JSONResponse(
            {
                "message": (
                    "Group Management Web API is running, "
                    "but frontend static bundle is not built yet."
                ),
                "docs": "./api/docs",
            }
        )

    return app
