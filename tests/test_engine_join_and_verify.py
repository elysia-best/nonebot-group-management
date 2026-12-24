from datetime import datetime, timezone, timedelta

import pytest


@pytest.mark.asyncio
async def test_join_audit_blacklist_and_keywords(isolated_service):
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.storage.schemas import (
        GroupSettings,
        JoinAuditMode,
    )

    svc = isolated_service
    group_key = "OneBot V11:10001"
    settings = GroupSettings()
    settings.join_audit.mode = JoinAuditMode.HYBRID
    settings.join_audit.accept_keywords = ["NoneBot"]
    settings.join_audit.reject_keywords = ["刷单"]
    await svc.repo.update_group_settings(group_key, settings)

    req_ok = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="10001",
        group_key=group_key,
        user_id="101",
        request_token="f1",
        comment="来学习 NoneBot",
    )
    d1 = await svc.join_audit.evaluate_request(req_ok, settings)
    assert d1.decision == "approve"

    req_bad = req_ok.model_copy(
        update={"user_id": "102", "request_token": "f2", "comment": "兼职刷单日赚500"}
    )
    d2 = await svc.join_audit.evaluate_request(req_bad, settings)
    assert d2.decision == "reject"
    assert d2.risk_score >= 80

    req_mid = req_ok.model_copy(
        update={"user_id": "103", "request_token": "f3", "comment": "你好"}
    )
    d3 = await svc.join_audit.evaluate_request(req_mid, settings)
    assert d3.decision == "manual"

    await svc.repo.add_blacklist(group_key, "104", reason="历史封禁")
    req_bl = req_ok.model_copy(
        update={"user_id": "104", "request_token": "f4", "comment": "NoneBot"}
    )
    d4 = await svc.join_audit.evaluate_request(req_bl, settings)
    assert d4.decision == "reject"
    assert d4.risk_score == 100


@pytest.mark.asyncio
async def test_join_audit_qq_auto_approved_and_risk_tips(isolated_service):
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.storage.schemas import QARule, GroupSettings

    svc = isolated_service
    group_key = "QQ:G1"
    settings = GroupSettings()
    settings.join_audit.qa_rules = [
        QARule(question="框架", expected_answers=["nonebot2"])
    ]
    await svc.repo.update_group_settings(group_key, settings)

    req_auto = NormalizedJoinRequest(
        adapter_name="QQ",
        bot_self_id="2",
        group_id="G1",
        group_key=group_key,
        user_id="U1",
        request_token="jr1",
        auto_approved_strategy_id="strategy_1",
    )
    d_auto = await svc.join_audit.evaluate_request(req_auto, settings)
    assert d_auto.decision == "auto_approved"

    req_risk = NormalizedJoinRequest(
        adapter_name="QQ",
        bot_self_id="2",
        group_id="G1",
        group_key=group_key,
        user_id="U2",
        request_token="jr2",
        risk_tips="账号近期存在异常",
        qa_pairs=[("框架", "nonebot2")],
    )
    d_risk = await svc.join_audit.evaluate_request(req_risk, settings)
    assert d_risk.risk_score == 45
    assert d_risk.decision == "manual"


@pytest.mark.asyncio
async def test_verification_math_downgrade_retry_and_timeout(isolated_service):
    from nonebot_plugin_group_management.adapters.base import AdapterCapabilities
    from nonebot_plugin_group_management.storage.schemas import (
        ActionType,
        VerifyMode,
        PunishAction,
        VerifyStatus,
        GroupSettings,
    )

    svc = isolated_service
    group_key = "OneBot V11:20002"
    settings = GroupSettings()
    settings.verification.enabled = True
    settings.verification.mode = VerifyMode.BUTTON
    settings.verification.max_attempts = 2
    settings.verification.timeout_action = PunishAction.KICK
    await svc.repo.update_group_settings(group_key, settings)

    ob_caps = AdapterCapabilities(
        adapter_name="OneBot V11",
        approve_join_request=True,
        mute=True,
        kick=True,
        ban=True,
        delete_message=True,
        button_interaction=False,
    )
    row, plan = await svc.verification.start_verification(
        group_key=group_key,
        adapter="OneBot V11",
        bot_self_id="1",
        group_id="20002",
        user_id="555",
        username="Alice",
        settings=settings,
        capabilities=ob_caps,
    )
    assert row.mode == VerifyMode.MATH.value
    assert any(a.action_type == ActionType.SEND_MESSAGE for a in plan.actions)

    out_wrong = await svc.verification.submit_answer(
        group_key, "555", "wrong-answer", settings, message_id="m1"
    )
    assert out_wrong is not None
    assert out_wrong.status == VerifyStatus.PENDING

    out_ok = await svc.verification.submit_answer(
        group_key, "555", row.expected_answer, settings, message_id="m2"
    )
    assert out_ok is not None
    assert out_ok.status == VerifyStatus.PASSED
    assert out_ok.should_welcome is True

    row2, _ = await svc.verification.start_verification(
        group_key=group_key,
        adapter="OneBot V11",
        bot_self_id="1",
        group_id="20002",
        user_id="666",
        username="Bob",
        settings=settings,
        capabilities=ob_caps,
    )
    past = datetime.now(timezone.utc) - timedelta(seconds=5)
    await svc.repo.update_verification(row2.id, expires_at=past)
    timeouts = await svc.verification.process_timeouts()
    assert len(timeouts) == 1
    assert timeouts[0].status == VerifyStatus.TIMEOUT
    assert any(a.action_type == ActionType.KICK for a in timeouts[0].plan.actions)


@pytest.mark.asyncio
async def test_verification_button_qq(isolated_service):
    from nonebot_plugin_group_management.adapters.base import AdapterCapabilities
    from nonebot_plugin_group_management.storage.schemas import (
        ActionType,
        VerifyMode,
        VerifyStatus,
        GroupSettings,
    )

    svc = isolated_service
    group_key = "QQ:GROUP_BTN"
    settings = GroupSettings()
    settings.verification.enabled = True
    settings.verification.mode = VerifyMode.BUTTON
    settings.verification.mute_before_verify = True
    qq_caps = AdapterCapabilities(
        adapter_name="QQ",
        approve_join_request=True,
        mute=True,
        kick=True,
        ban=True,
        delete_message=True,
        button_interaction=True,
    )
    row, plan = await svc.verification.start_verification(
        group_key=group_key,
        adapter="QQ",
        bot_self_id="2",
        group_id="GROUP_BTN",
        user_id="U_BTN",
        username="Charlie",
        settings=settings,
        capabilities=qq_caps,
    )
    assert row.mode == VerifyMode.BUTTON.value
    assert row.button_token is not None
    assert any(a.action_type == ActionType.MUTE for a in plan.actions)

    assert await svc.verification.submit_button_token(row.button_token, "OTHER") is None
    out = await svc.verification.submit_button_token(row.button_token, "U_BTN")
    assert out is not None
    assert out.status == VerifyStatus.PASSED
    assert any(a.action_type == ActionType.UNMUTE for a in out.plan.actions)
