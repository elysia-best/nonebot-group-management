import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fake import fake_group_message_event_v11
from nonebot.adapters.onebot.v11.event import Sender


def _mock_openai_completion(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


def _install_fake_openai(monkeypatch, create_mock: AsyncMock):
    init_calls: list[dict] = []

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            init_calls.append(kwargs)
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create_mock))

    monkeypatch.setattr("openai.AsyncOpenAI", FakeAsyncOpenAI)
    return init_calls


async def _seed_default_provider(svc, **overrides):
    data = {
        "name": "TestOpenAI",
        "base_url": "https://api.example.com/v1",
        "api_key": "sk-test-123456789",
        "model": "gpt-4o-mini",
        "timeout_sec": 15,
        "temperature": 0.1,
        "max_tokens": 512,
        "enabled": True,
        "is_default": True,
    }
    data.update(overrides)
    return await svc.repo.create_ai_provider(**data)


@pytest.mark.asyncio
async def test_spec_ai_01_uses_openai_async_chat_completions_only(
    isolated_service, monkeypatch
):
    """SPEC-AI-01: 仅通过 openai.AsyncOpenAI 的 chat.completions.create 调用"""
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    await _seed_default_provider(svc)

    create_mock = AsyncMock(
        return_value=_mock_openai_completion(
            '{"risk_score": 10, "decision": "approve", '
            '"reason": "正常技术交流申请", "prompt_injection_detected": false}'
        )
    )
    init_calls = _install_fake_openai(monkeypatch, create_mock)

    settings = GroupSettings()
    settings.ai.enabled = True
    settings.ai.join_audit_enabled = True
    req = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="20001",
        group_key="OneBot V11:20001",
        user_id="5001",
        username="DevUser",
        user_level=20,
        comment="学习 Python",
    )

    res = await svc.ai_audit.audit_join_request(req, settings)
    assert res.fallback is False
    assert res.decision == "approve"
    assert len(init_calls) == 1
    assert init_calls[0]["base_url"] == "https://api.example.com/v1"
    assert init_calls[0]["api_key"] == "sk-test-123456789"
    assert init_calls[0]["timeout"] == 15

    create_mock.assert_awaited_once()
    create_call = create_mock.await_args
    assert create_call is not None
    kwargs = create_call.kwargs
    assert kwargs["model"] == "gpt-4o-mini"
    assert kwargs["temperature"] == 0.1
    assert kwargs["max_tokens"] == 512
    assert kwargs.get("stream", False) is False
    assert len(kwargs["messages"]) == 2
    assert kwargs["messages"][0]["role"] == "system"
    assert kwargs["messages"][1]["role"] == "user"


@pytest.mark.asyncio
async def test_spec_ai_02_parses_markdown_fenced_json_response(
    isolated_service, monkeypatch
):
    """SPEC-AI-02: 兼容 Markdown 代码块包裹的 JSON 响应解析"""
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    await _seed_default_provider(svc)

    fenced = (
        "```json\n"
        '{"risk_score": 65, "decision": "manual", '
        '"reason": "疑似广告小号", "prompt_injection_detected": false}\n'
        "```"
    )
    create_mock = AsyncMock(return_value=_mock_openai_completion(fenced))
    _install_fake_openai(monkeypatch, create_mock)

    settings = GroupSettings()
    settings.ai.enabled = True
    req = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="20002",
        group_key="OneBot V11:20002",
        user_id="5002",
        comment="你好",
    )
    res = await svc.ai_audit.audit_join_request(req, settings)
    assert res.risk_score == 65
    assert res.decision == "manual"
    assert res.reason == "疑似广告小号"
    assert res.prompt_injection_detected is False
    assert res.fallback is False


@pytest.mark.asyncio
async def test_spec_ai_03_join_audit_fusion_and_token_saving_skip(
    isolated_service, monkeypatch
):
    """SPEC-AI-03: AI 入群审核与规则评分融合及跳过条件"""
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    await _seed_default_provider(svc)
    group_key = "OneBot V11:20003"
    settings = GroupSettings()
    settings.ai.enabled = True
    settings.ai.join_audit_enabled = True
    settings.join_audit.reject_keywords = ["刷单"]
    await svc.repo.update_group_settings(group_key, settings)

    # 情况 1: 规则分 0，AI 返回 85/reject -> 最终 85/reject
    create_mock = AsyncMock(
        return_value=_mock_openai_completion(
            '{"risk_score": 85, "decision": "reject", '
            '"reason": "个人签名含灰产引流", "prompt_injection_detected": false}'
        )
    )
    _install_fake_openai(monkeypatch, create_mock)

    req_1 = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="20003",
        group_key=group_key,
        user_id="5011",
        user_level=20,
        user_bio="专业灰产引流",
        comment="你好",
    )
    d1 = await svc.join_audit.evaluate_request(req_1, settings)
    assert d1.risk_score == 85
    assert d1.decision == "reject"
    assert any("个人签名含灰产引流" in r for r in d1.risk_reasons)
    assert create_mock.await_count == 1

    # 情况 2: 规则分 45（Lv.3 新号），AI 返回 15/approve -> max(45, 15)=45，仍为 manual
    create_mock_2 = AsyncMock(
        return_value=_mock_openai_completion(
            '{"risk_score": 15, "decision": "approve", '
            '"reason": "附言正常", "prompt_injection_detected": false}'
        )
    )
    _install_fake_openai(monkeypatch, create_mock_2)
    req_2 = req_1.model_copy(
        update={"user_id": "5012", "user_level": 3, "user_bio": ""}
    )
    d2 = await svc.join_audit.evaluate_request(req_2, settings)
    assert d2.risk_score == 45
    assert d2.decision == "manual"
    assert create_mock_2.await_count == 1

    # 情况 3: 命中黑名单 / 拒绝关键词 / auto_approved_strategy_id -> 不调用 AI
    create_mock_3 = AsyncMock()
    _install_fake_openai(monkeypatch, create_mock_3)

    req_kw = req_1.model_copy(
        update={"user_id": "5013", "comment": "兼职刷单", "user_bio": ""}
    )
    d_kw = await svc.join_audit.evaluate_request(req_kw, settings)
    assert d_kw.decision == "reject"

    await svc.repo.add_blacklist(group_key, "5014", reason="黑名单")
    req_bl = req_1.model_copy(update={"user_id": "5014", "user_bio": ""})
    d_bl = await svc.join_audit.evaluate_request(req_bl, settings)
    assert d_bl.decision == "reject"

    req_auto = req_1.model_copy(
        update={"user_id": "5015", "auto_approved_strategy_id": "s1"}
    )
    d_auto = await svc.join_audit.evaluate_request(req_auto, settings)
    assert d_auto.decision == "auto_approved"
    assert create_mock_3.await_count == 0


@pytest.mark.asyncio
async def test_spec_ai_04_message_audit_triggers_punishment_and_stops_propagation(
    isolated_service, monkeypatch
):
    """SPEC-AI-04: AI 群消息审核命中违规并联动阶梯惩罚引擎"""
    from nonebot_plugin_group_management.storage.schemas import (
        PunishAction,
        GroupSettings,
    )
    from nonebot_plugin_group_management.handlers.message_pipeline import (
        handle_moderation,
    )

    svc = isolated_service
    await _seed_default_provider(svc)
    group_key = "OneBot V11:20004"
    settings = GroupSettings()
    settings.ai.enabled = True
    settings.ai.message_audit_enabled = True
    settings.ai.message_violation_threshold = 70
    settings.ai.max_auto_action = PunishAction.MUTE
    settings.ai.delete_violation_message = True
    await svc.repo.update_group_settings(group_key, settings)

    create_mock = AsyncMock(
        return_value=_mock_openai_completion(
            '{"violation": true, "risk_score": 88, "category": "spam_ad", '
            '"suggested_action": "warn", "reason": "疑似站外引流广告", '
            '"prompt_injection_detected": false}'
        )
    )
    _install_fake_openai(monkeypatch, create_mock)

    bot = SimpleNamespace(
        adapter=SimpleNamespace(get_name=lambda: "OneBot V11"),
        self_id="1",
        call_api=AsyncMock(return_value=None),
    )
    event = fake_group_message_event_v11(
        group_id=20004,
        user_id=6001,
        message_id=98765,
        message="加我微信 xxx 免费领内部资料包",
        sender=Sender(nickname="Spammer", role="member"),
    )
    matcher = MagicMock()

    await handle_moderation(bot, event, matcher)  # type: ignore[arg-type]

    create_mock.assert_awaited_once()
    matcher.stop_propagation.assert_called_once()
    # 验证删除消息调用
    deleted_calls = [
        c for c in bot.call_api.await_args_list if c.args[0] == "delete_msg"
    ]
    assert len(deleted_calls) == 1
    # 验证写入警告记录（source="ai_moderation"）
    warnings, total = await svc.repo.list_warnings(group_key=group_key, user_id="6001")
    assert total == 1
    assert warnings[0].source == "ai_moderation"
    # 验证审计日志记录
    logs, _ = await svc.repo.list_audit_logs(
        group_key=group_key, module="ai_moderation"
    )
    assert len(logs) >= 1


@pytest.mark.asyncio
async def test_spec_ai_05_message_audit_skip_conditions(isolated_service, monkeypatch):
    """SPEC-AI-05: 跳过条件（管理员豁免 / 过短消息 / 本地规则已命中 / 未达阈值）"""
    from nonebot_plugin_group_management.storage.schemas import GroupSettings
    from nonebot_plugin_group_management.handlers.message_pipeline import (
        handle_moderation,
    )

    svc = isolated_service
    await _seed_default_provider(svc)
    group_key = "OneBot V11:20005"
    settings = GroupSettings()
    settings.ai.enabled = True
    settings.ai.message_audit_enabled = True
    settings.ai.exempt_admins = True
    settings.ai.min_message_length = 4
    settings.ai.message_violation_threshold = 70
    await svc.repo.update_group_settings(group_key, settings)
    await svc.repo.add_banned_word(group_key, "本地违禁词")

    create_mock = AsyncMock(
        return_value=_mock_openai_completion(
            '{"violation": true, "risk_score": 50, "category": "mild", '
            '"suggested_action": "warn", "reason": "轻微情绪化", '
            '"prompt_injection_detected": false}'
        )
    )
    _install_fake_openai(monkeypatch, create_mock)

    bot = SimpleNamespace(
        adapter=SimpleNamespace(get_name=lambda: "OneBot V11"),
        self_id="1",
        call_api=AsyncMock(return_value=None),
    )

    # (a) 管理员豁免
    m_admin = MagicMock()
    ev_admin = fake_group_message_event_v11(
        group_id=20005,
        user_id=7001,
        message="这是一段管理员消息",
        sender=Sender(nickname="Admin", role="admin"),
    )
    await handle_moderation(bot, ev_admin, m_admin)  # type: ignore[arg-type]
    assert create_mock.await_count == 0

    # (b) 过短消息 ("收到", len 2 < 4)
    m_short = MagicMock()
    ev_short = fake_group_message_event_v11(
        group_id=20005,
        user_id=7002,
        message="收到",
        sender=Sender(nickname="Member", role="member"),
    )
    await handle_moderation(bot, ev_short, m_short)  # type: ignore[arg-type]
    assert create_mock.await_count == 0

    # (c) 已命中本地违禁词
    m_bw = MagicMock()
    ev_bw = fake_group_message_event_v11(
        group_id=20005,
        user_id=7003,
        message="这里包含本地违禁词",
        sender=Sender(nickname="Member", role="member"),
    )
    await handle_moderation(bot, ev_bw, m_bw)  # type: ignore[arg-type]
    assert create_mock.await_count == 0

    # (d) 低于阈值 (risk_score=50 < 70) -> 调用 AI 但不惩罚、不阻断后续管道
    m_low = MagicMock()
    ev_low = fake_group_message_event_v11(
        group_id=20005,
        user_id=7004,
        message="这段正常的群聊讨论内容",
        sender=Sender(nickname="Member", role="member"),
    )
    await handle_moderation(bot, ev_low, m_low)  # type: ignore[arg-type]
    assert create_mock.await_count == 1
    m_low.stop_propagation.assert_not_called()
    _, warn_total = await svc.repo.list_warnings(group_key=group_key, user_id="7004")
    assert warn_total == 0


@pytest.mark.asyncio
async def test_spec_ai_06_safe_degradation_on_missing_provider_api_error_or_bad_json(
    isolated_service, monkeypatch
):
    """SPEC-AI-06: 无可用提供商 / API 异常 / 非法 JSON 的安全降级"""
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.context.models import UnifiedContext
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    group_key = "OneBot V11:20006"
    settings = GroupSettings()
    settings.ai.enabled = True
    settings.ai.join_audit_enabled = True
    settings.ai.message_audit_enabled = True
    await svc.repo.update_group_settings(group_key, settings)

    req = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="20006",
        group_key=group_key,
        user_id="8001",
        user_level=20,
        comment="你好",
    )
    ctx = UnifiedContext(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="20006",
        group_key=group_key,
        user_id="8001",
        user_name="User8001",
        plain_text="正常聊天消息内容",
    )

    # 1. 未配置任何提供商 -> 安全降级
    d_no_prov = await svc.join_audit.evaluate_request(req, settings)
    assert d_no_prov.decision == "approve"
    row_no_prov = await svc.repo.get_join_request(d_no_prov.request_id)
    assert row_no_prov is not None
    assert json.loads(row_no_prov.verify_info_json)["ai_audit"]["fallback"] is True
    assert await svc.ai_audit.audit_message(ctx, settings) is None

    # 2. OpenAI API 抛出异常（超时/限流）-> 安全降级
    await _seed_default_provider(svc)
    err_mock = AsyncMock(side_effect=TimeoutError("Request timed out"))
    _install_fake_openai(monkeypatch, err_mock)

    d_err = await svc.join_audit.evaluate_request(
        req.model_copy(update={"user_id": "8002"}), settings
    )
    assert d_err.decision == "approve"
    row_err = await svc.repo.get_join_request(d_err.request_id)
    assert row_err is not None
    assert json.loads(row_err.verify_info_json)["ai_audit"]["fallback"] is True
    assert await svc.ai_audit.audit_message(ctx, settings) is None

    # 3. 模型返回非 JSON / 缺字段 -> 安全降级
    bad_json_mock = AsyncMock(
        return_value=_mock_openai_completion("对不起，我无法处理该请求。")
    )
    _install_fake_openai(monkeypatch, bad_json_mock)

    d_bad = await svc.join_audit.evaluate_request(
        req.model_copy(update={"user_id": "8003"}), settings
    )
    assert d_bad.decision == "approve"
    row_bad = await svc.repo.get_join_request(d_bad.request_id)
    assert row_bad is not None
    assert json.loads(row_bad.verify_info_json)["ai_audit"]["fallback"] is True
    assert await svc.ai_audit.audit_message(ctx, settings) is None
