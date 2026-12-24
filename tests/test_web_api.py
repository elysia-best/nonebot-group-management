from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest


@pytest.mark.asyncio
async def test_web_api_auth_crud_and_join_approval(isolated_service, monkeypatch):
    from nonebot_plugin_group_management.web.router import create_web_app
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    app = create_web_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_health = await client.get("/api/v1/health")
        assert r_health.status_code == 200

        r_unauth = await client.get("/api/v1/overview")
        assert r_unauth.status_code == 401

        r_bad = await client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "wrong"},
        )
        assert r_bad.status_code == 401

        r_login = await client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "test-password-123"},
        )
        assert r_login.status_code == 200
        token = r_login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        gk = "OneBot V11:90009"
        settings = GroupSettings()
        settings.welcome.enabled = True
        settings.welcome.template = "Welcome {user_name}!"
        r_put = await client.put(
            f"/api/v1/groups/{gk}/settings",
            headers=headers,
            json={"group_name": "Web测试群", "settings": settings.model_dump()},
        )
        assert r_put.status_code == 200
        assert r_put.json()["settings"]["welcome"]["enabled"] is True

        r_batch = await client.post(
            f"/api/v1/groups/{gk}/banned-words/batch",
            headers=headers,
            json={"patterns": ["坏词1", "坏词2", "坏词1"], "match_mode": "contains"},
        )
        assert r_batch.status_code == 200
        assert r_batch.json()["created"] == 2
        first_id = r_batch.json()["items"][0]["id"]
        r_del = await client.delete(f"/api/v1/banned-words/{first_id}", headers=headers)
        assert r_del.status_code == 200

        r_ar = await client.post(
            f"/api/v1/groups/{gk}/auto-replies",
            headers=headers,
            json={
                "name": "文档",
                "triggers": ["docs", "文档"],
                "reply_template": "请查看 docs/",
                "match_mode": "contains",
            },
        )
        assert r_ar.status_code == 200
        ar_id = r_ar.json()["id"]
        r_ar_list = await client.get(
            f"/api/v1/groups/{gk}/auto-replies", headers=headers
        )
        assert len(r_ar_list.json()["items"]) == 1
        assert (
            await client.delete(f"/api/v1/auto-replies/{ar_id}", headers=headers)
        ).status_code == 200

        req_row = await svc.repo.create_join_request(
            group_key=gk,
            adapter="OneBot V11",
            bot_self_id="bot1",
            group_id="90009",
            user_id="u888",
            username="Applicant",
            request_token="flag-web-1",
            comment="你好",
            risk_score=45,
            risk_reasons=["待人工确认"],
            status="pending",
        )
        fake_bot = SimpleNamespace(
            adapter=SimpleNamespace(get_name=lambda: "OneBot V11"),
            self_id="bot1",
            call_api=AsyncMock(return_value=None),
        )
        monkeypatch.setattr(
            "nonebot_plugin_group_management.services.find_online_bot",
            lambda _sid, _adp: fake_bot,
        )
        r_approve = await client.post(
            f"/api/v1/join-requests/{req_row.id}/approve",
            headers=headers,
        )
        assert r_approve.status_code == 200
        assert r_approve.json()["ok"] is True
        fake_bot.call_api.assert_awaited_once_with(
            "set_group_add_request",
            flag="flag-web-1",
            sub_type="add",
            approve=True,
        )

        r_logs = await client.get("/api/v1/audit-logs", headers=headers)
        assert r_logs.status_code == 200
        assert r_logs.json()["total"] >= 3

        r_ov = await client.get("/api/v1/overview", headers=headers)
        assert r_ov.status_code == 200
        assert r_ov.json()["stats"]["group_count"] == 1
