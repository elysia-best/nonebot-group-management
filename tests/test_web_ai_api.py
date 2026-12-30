from types import SimpleNamespace
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import httpx2
import openai
import pytest


async def _get_auth_headers(client: httpx.AsyncClient) -> dict[str, str]:
    r_login = await client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "test-password-123"},
    )
    assert r_login.status_code == 200
    token = r_login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_spec_web_ai_01_providers_crud_auth_masking_and_audit_logs(
    isolated_service,
):
    """SPEC-WEB-AI-01: AI 提供商列表与增删改（鉴权、Key 脱敏、审计日志）"""
    from nonebot_plugin_group_management.web.router import create_web_app

    app = create_web_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. 未鉴权访问返回 401
        r_unauth = await client.get("/api/v1/ai/providers")
        assert r_unauth.status_code == 401

        headers = await _get_auth_headers(client)

        # 2. 创建提供商 A
        secret_key = "sk-secret123456"
        r_create = await client.post(
            "/api/v1/ai/providers",
            headers=headers,
            json={
                "name": "DeepSeek",
                "base_url": "https://api.deepseek.com/v1",
                "api_key": secret_key,
                "model": "deepseek-chat",
                "is_default": True,
            },
        )
        assert r_create.status_code == 200
        created = r_create.json()
        assert created["api_key_masked"] == "sk-****3456"
        assert created["has_api_key"] is True
        assert secret_key not in r_create.text
        provider_id = created["id"]

        # 3. 查询列表
        r_list = await client.get("/api/v1/ai/providers", headers=headers)
        assert r_list.status_code == 200
        assert secret_key not in r_list.text
        assert len(r_list.json()["items"]) == 1
        assert r_list.json()["items"][0]["api_key_masked"] == "sk-****3456"

        # 4. 更新时不传 api_key，应保留原有 api_key
        r_put = await client.put(
            f"/api/v1/ai/providers/{provider_id}",
            headers=headers,
            json={"model": "deepseek-reasoner"},
        )
        assert r_put.status_code == 200
        assert r_put.json()["model"] == "deepseek-reasoner"
        assert r_put.json()["has_api_key"] is True
        assert r_put.json()["api_key_masked"] == "sk-****3456"

        # 更新不存在 ID 返回 404
        r_put_404 = await client.put(
            "/api/v1/ai/providers/99999",
            headers=headers,
            json={"model": "gpt-4o-mini"},
        )
        assert r_put_404.status_code == 404

        # 5. 删除及重复删除
        r_del = await client.delete(
            f"/api/v1/ai/providers/{provider_id}", headers=headers
        )
        assert r_del.status_code == 200
        assert r_del.json() == {"deleted": True}

        r_del_again = await client.delete(
            f"/api/v1/ai/providers/{provider_id}", headers=headers
        )
        assert r_del_again.status_code == 404

        # 6. 审计日志（module="ai_config"）不含明文 api_key
        r_logs = await client.get(
            "/api/v1/audit-logs", headers=headers, params={"module": "ai_config"}
        )
        assert r_logs.status_code == 200
        assert r_logs.json()["total"] >= 3
        assert secret_key not in r_logs.text


@pytest.mark.asyncio
async def test_spec_web_ai_02_default_provider_mutual_exclusion(isolated_service):
    """SPEC-WEB-AI-02: 默认提供商互斥切换"""
    from nonebot_plugin_group_management.web.router import create_web_app

    app = create_web_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = await _get_auth_headers(client)

        r_a = await client.post(
            "/api/v1/ai/providers",
            headers=headers,
            json={
                "name": "ProviderA",
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-aaaaaaaaaaaa",
                "model": "gpt-4o-mini",
                "is_default": True,
            },
        )
        assert r_a.status_code == 200
        id_a = r_a.json()["id"]

        r_b = await client.post(
            "/api/v1/ai/providers",
            headers=headers,
            json={
                "name": "ProviderB",
                "base_url": "https://api.deepseek.com/v1",
                "api_key": "sk-bbbbbbbbbbbb",
                "model": "deepseek-chat",
                "is_default": True,
            },
        )
        assert r_b.status_code == 200
        id_b = r_b.json()["id"]

        r_list = await client.get("/api/v1/ai/providers", headers=headers)
        assert r_list.status_code == 200
        by_id = {item["id"]: item for item in r_list.json()["items"]}
        assert by_id[id_b]["is_default"] is True
        assert by_id[id_a]["is_default"] is False

        # 通过 PUT 切回 A 为默认
        r_switch = await client.put(
            f"/api/v1/ai/providers/{id_a}",
            headers=headers,
            json={"is_default": True},
        )
        assert r_switch.status_code == 200
        r_list2 = await client.get("/api/v1/ai/providers", headers=headers)
        by_id2 = {item["id"]: item for item in r_list2.json()["items"]}
        assert by_id2[id_a]["is_default"] is True
        assert by_id2[id_b]["is_default"] is False


@pytest.mark.asyncio
async def test_spec_web_ai_03_provider_validation_errors(isolated_service):
    """SPEC-WEB-AI-03: 提供商参数校验错误返回 422 且不入库"""
    from nonebot_plugin_group_management.web.router import create_web_app

    app = create_web_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = await _get_auth_headers(client)

        invalid_payloads = [
            {"name": "BadURL", "base_url": "ftp://bad", "model": "gpt-4o-mini"},
            {"name": "EmptyURL", "base_url": "", "model": "gpt-4o-mini"},
            {
                "name": "EmptyModel",
                "base_url": "https://api.openai.com/v1",
                "model": "",
            },
            {
                "name": "BadTimeout",
                "base_url": "https://api.openai.com/v1",
                "model": "gpt-4o-mini",
                "timeout_sec": 0,
            },
            {
                "name": "BadTemp",
                "base_url": "https://api.openai.com/v1",
                "model": "gpt-4o-mini",
                "temperature": 5.0,
            },
        ]
        for payload in invalid_payloads:
            resp = await client.post(
                "/api/v1/ai/providers", headers=headers, json=payload
            )
            assert resp.status_code == 422

        r_list = await client.get("/api/v1/ai/providers", headers=headers)
        assert r_list.status_code == 200
        assert r_list.json()["items"] == []


@pytest.mark.asyncio
async def test_spec_web_ai_04_provider_connectivity_test_endpoint(
    isolated_service, monkeypatch
):
    """SPEC-WEB-AI-04: AI 提供商连通性测试端点"""
    from nonebot_plugin_group_management.web.router import create_web_app

    app = create_web_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = await _get_auth_headers(client)
        r_create = await client.post(
            "/api/v1/ai/providers",
            headers=headers,
            json={
                "name": "PingTest",
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-ping12345678",
                "model": "gpt-4o-mini",
            },
        )
        assert r_create.status_code == 200
        pid = r_create.json()["id"]

        # 场景 A: 正常返回 "OK"
        ok_create = AsyncMock(
            return_value=SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="OK"))]
            )
        )
        monkeypatch.setattr(
            "openai.AsyncOpenAI",
            lambda **_kw: SimpleNamespace(
                chat=SimpleNamespace(completions=SimpleNamespace(create=ok_create))
            ),
        )
        r_ok = await client.post(f"/api/v1/ai/providers/{pid}/test", headers=headers)
        assert r_ok.status_code == 200
        body_ok = r_ok.json()
        assert body_ok["ok"] is True
        assert body_ok["latency_ms"] >= 0
        assert body_ok["model"] == "gpt-4o-mini"
        assert body_ok["reply"] == "OK"
        assert body_ok["error"] is None

        # 场景 B: AuthenticationError -> 返回 200 且 ok=false
        auth_err = openai.AuthenticationError(
            "Invalid API key",
            response=httpx2.Response(401, request=httpx2.Request("POST", "https://x")),
            body=None,
        )
        fail_create = AsyncMock(side_effect=auth_err)
        monkeypatch.setattr(
            "openai.AsyncOpenAI",
            lambda **_kw: SimpleNamespace(
                chat=SimpleNamespace(completions=SimpleNamespace(create=fail_create))
            ),
        )
        r_fail = await client.post(f"/api/v1/ai/providers/{pid}/test", headers=headers)
        assert r_fail.status_code == 200
        body_fail = r_fail.json()
        assert body_fail["ok"] is False
        assert body_fail["latency_ms"] >= 0
        assert body_fail["model"] == "gpt-4o-mini"
        assert body_fail["reply"] is None
        assert body_fail["error"]

        # 场景 C: 不存在的 provider_id=9999 -> 404
        r_404 = await client.post("/api/v1/ai/providers/9999/test", headers=headers)
        assert r_404.status_code == 404


@pytest.mark.asyncio
async def test_spec_web_ai_05_builtin_prompts_preview_endpoint(isolated_service):
    """SPEC-WEB-AI-05: 内置防注入系统提示词只读预览端点"""
    from nonebot_plugin_group_management.web.router import create_web_app

    app = create_web_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = await _get_auth_headers(client)
        r = await client.get("/api/v1/ai/prompts", headers=headers)
        assert r.status_code == 200
        data = r.json()
        assert len(data["join_audit_system_prompt"]) > 50
        assert len(data["message_audit_system_prompt"]) > 50


@pytest.mark.asyncio
async def test_spec_web_ai_06_group_ai_settings_save_and_legacy_compatibility(
    isolated_service,
):
    """SPEC-WEB-AI-06: 分群 AI 配置保存与旧群记录读取兼容性"""
    from nonebot_plugin_group_management.web.router import create_web_app
    from nonebot_plugin_group_management.storage.models import GroupConfigRow
    from nonebot_plugin_group_management.storage.schemas import (
        PunishAction,
        GroupSettings,
    )

    svc = isolated_service
    app = create_web_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = await _get_auth_headers(client)
        gk = "OneBot V11:91001"
        settings = GroupSettings()
        settings.ai.enabled = True
        settings.ai.provider_id = 3
        settings.ai.custom_rules = "禁止发广告与代考"
        settings.ai.max_auto_action = PunishAction.MUTE

        r_put = await client.put(
            f"/api/v1/groups/{gk}/settings",
            headers=headers,
            json={"group_name": "AI测试群", "settings": settings.model_dump()},
        )
        assert r_put.status_code == 200

        r_get = await client.get(f"/api/v1/groups/{gk}", headers=headers)
        assert r_get.status_code == 200
        ai_data = r_get.json()["settings"]["ai"]
        assert ai_data["enabled"] is True
        assert ai_data["provider_id"] == 3
        assert ai_data["custom_rules"] == "禁止发广告与代考"
        assert ai_data["max_auto_action"] == "mute"

        # 旧群记录（settings_json 中不含 ai 字段）读取时自动补齐默认 AIConfig
        legacy_gk = "OneBot V11:91002"
        async with svc.repo.db.session() as sess:
            sess.add(
                GroupConfigRow(
                    group_key=legacy_gk,
                    adapter="OneBot V11",
                    group_id="91002",
                    group_name="旧群",
                    settings_json='{"welcome": {"enabled": false}}',
                )
            )
            await sess.commit()

        r_legacy = await client.get(f"/api/v1/groups/{legacy_gk}", headers=headers)
        assert r_legacy.status_code == 200
        legacy_ai = r_legacy.json()["settings"]["ai"]
        assert legacy_ai["enabled"] is False
        assert legacy_ai["join_audit_enabled"] is True
        assert legacy_ai["message_audit_enabled"] is True


def test_spec_web_ai_07_frontend_ai_views_and_navigation():
    """SPEC-WEB-AI-07: Web 前端页面、路由与导航集成"""
    frontend_root = Path(__file__).resolve().parent.parent / "frontend" / "src"

    router_text = (frontend_root / "router" / "index.ts").read_text(encoding="utf-8")
    assert "/ai-config" in router_text
    assert "AIConfigView" in router_text

    app_text = (frontend_root / "App.vue").read_text(encoding="utf-8")
    assert "/ai-config" in app_text
    assert "AI 配置" in app_text

    ai_view_path = frontend_root / "views" / "AIConfigView.vue"
    assert ai_view_path.exists()
    ai_view_text = ai_view_path.read_text(encoding="utf-8")
    for preset in ("OpenAI", "DeepSeek", "Ollama"):
        assert preset in ai_view_text
    assert "测试连接" in ai_view_text

    group_view_text = (frontend_root / "views" / "GroupConfigView.vue").read_text(
        encoding="utf-8"
    )
    assert "AI 智能群管" in group_view_text

    join_view_text = (frontend_root / "views" / "JoinRequestsView.vue").read_text(
        encoding="utf-8"
    )
    assert "user_level" in join_view_text
    assert "user_bio" in join_view_text
    assert "ai_audit" in join_view_text
