import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fake import fake_group_request_event_v11
from nonebot.adapters.qq import Adapter as QQAdapter
from nonebot.adapters.onebot.v11 import Adapter as OnebotV11Adapter


def _make_ob11_bot(call_api_mock: AsyncMock):
    return SimpleNamespace(
        adapter=SimpleNamespace(get_name=lambda: OnebotV11Adapter.get_name()),
        self_id="bot1",
        call_api=call_api_mock,
    )


@pytest.mark.asyncio
async def test_spec_profile_01_onebot_v11_level_and_bio_fields(isolated_service):
    """SPEC-PROFILE-01: OneBot V11 获取陌生人等级与签名（标准与兼容字段）"""
    from nonebot_plugin_group_management.context import (
        UserProfile,
        clear_role_cache,
        resolve_user_profile,
    )

    call_api = AsyncMock(
        return_value={
            "user_id": 123456,
            "nickname": "Alice",
            "qqLevel": 7,
            "sign": "接单推广加V",
        }
    )
    bot = _make_ob11_bot(call_api)
    profile = await resolve_user_profile(bot, user_id="123456")  # type: ignore[arg-type]
    assert profile == UserProfile(nickname="Alice", level=7, bio="接单推广加V")
    call_api.assert_awaited_once_with(
        "get_stranger_info", user_id=123456, no_cache=False
    )

    # 兼容字段：字符串等级、long_nick、personal_note、bio、负数等级规范化
    clear_role_cache()
    bot_alias = _make_ob11_bot(
        AsyncMock(
            return_value={
                "user_id": 234567,
                "nickname": "Bob",
                "level": "12",
                "long_nick": "  技术交流  ",
            }
        )
    )
    profile_alias = await resolve_user_profile(bot_alias, user_id="234567")  # type: ignore[arg-type]
    assert profile_alias == UserProfile(nickname="Bob", level=12, bio="技术交流")

    clear_role_cache()
    bot_neg = _make_ob11_bot(
        AsyncMock(
            return_value={
                "user_id": 345678,
                "nickname": "Charlie",
                "qqLevel": -1,
                "personal_note": "个人简介",
            }
        )
    )
    profile_neg = await resolve_user_profile(bot_neg, user_id="345678")  # type: ignore[arg-type]
    assert profile_neg == UserProfile(nickname="Charlie", level=None, bio="个人简介")

    clear_role_cache()
    bot_bio = _make_ob11_bot(
        AsyncMock(
            return_value={
                "user_id": 456789,
                "nickname": "Dave",
                "level": 18,
                "bio": "Python 开发者",
            }
        )
    )
    profile_bio = await resolve_user_profile(bot_bio, user_id="456789")  # type: ignore[arg-type]
    assert profile_bio == UserProfile(nickname="Dave", level=18, bio="Python 开发者")


@pytest.mark.asyncio
async def test_spec_profile_02_user_profile_ttl_cache_and_clear(isolated_service):
    """SPEC-PROFILE-02: 用户画像 TTL 缓存命中与清空"""
    from nonebot_plugin_group_management.context import (
        clear_role_cache,
        resolve_user_profile,
    )

    call_api = AsyncMock(
        return_value={
            "user_id": 123456,
            "nickname": "Alice",
            "qqLevel": 8,
            "sign": "hello",
        }
    )
    bot = _make_ob11_bot(call_api)

    p1 = await resolve_user_profile(bot, user_id="123456")  # type: ignore[arg-type]
    p2 = await resolve_user_profile(bot, user_id="123456")  # type: ignore[arg-type]
    assert p1.level == 8
    assert p1.bio == "hello"
    assert p2 == p1
    assert call_api.await_count == 1

    clear_role_cache()
    p3 = await resolve_user_profile(bot, user_id="123456")  # type: ignore[arg-type]
    assert p3 == p1
    assert call_api.await_count == 2


@pytest.mark.asyncio
async def test_spec_profile_03_non_onebot_and_error_degradation(isolated_service):
    """SPEC-PROFILE-03: 非 OneBot 适配器与 API 异常安全降级"""
    from nonebot_plugin_group_management.context import (
        UserProfile,
        resolve_user_profile,
    )

    qq_bot = SimpleNamespace(
        adapter=SimpleNamespace(get_name=lambda: QQAdapter.get_name()),
        self_id="qq1",
    )
    generic_bot = SimpleNamespace(
        adapter=SimpleNamespace(get_name=lambda: "Generic"),
        self_id="gen1",
    )
    assert await resolve_user_profile(qq_bot, user_id="u1") == UserProfile()  # type: ignore[arg-type]
    assert await resolve_user_profile(generic_bot, user_id="u1") == UserProfile()  # type: ignore[arg-type]

    # OneBot V11 异常与非 dict 返回安全降级，且不污染正常缓存
    flaky_call_api = AsyncMock(
        side_effect=[
            RuntimeError("network timeout"),
            "not-a-dict",
            {"user_id": 999, "nickname": "Recovered", "level": 15, "sign": "ok"},
        ]
    )
    ob_bot = _make_ob11_bot(flaky_call_api)
    assert await resolve_user_profile(ob_bot, user_id="999") == UserProfile()  # type: ignore[arg-type]
    assert await resolve_user_profile(ob_bot, user_id="999") == UserProfile()  # type: ignore[arg-type]
    recovered = await resolve_user_profile(ob_bot, user_id="999")  # type: ignore[arg-type]
    assert recovered == UserProfile(nickname="Recovered", level=15, bio="ok")


@pytest.mark.asyncio
async def test_spec_profile_04_join_request_auto_enriches_user_profile(
    isolated_service,
):
    """SPEC-PROFILE-04: 入群申请处理自动补全用户画像并持久化"""
    from nonebot_plugin_group_management.adapters.onebot_v11 import (
        normalize_onebot_v11_join_request,
    )
    from nonebot_plugin_group_management.handlers.join_request import (
        process_normalized_join_request,
    )

    svc = isolated_service
    group_key = "OneBot V11:87654321"
    settings = await svc.repo.get_group_settings(group_key)
    settings.join_audit.notify_group_on_manual = False
    await svc.repo.update_group_settings(group_key, settings)

    call_api = AsyncMock(
        return_value={
            "user_id": 20001,
            "nickname": "新人小号",
            "level": 4,
            "long_nick": "兼职刷单",
        }
    )
    bot = _make_ob11_bot(call_api)
    ev = fake_group_request_event_v11(
        group_id=87654321,
        user_id=20001,
        comment="你好",
        flag="flag-profile-04",
    )
    req = normalize_onebot_v11_join_request(bot, ev)  # type: ignore[arg-type]
    await process_normalized_join_request(bot, req, raw_event=ev)  # type: ignore[arg-type]

    rows, total = await svc.repo.list_join_requests(group_key=group_key)
    assert total == 1
    row = rows[0]
    assert row.username == "新人小号"
    verify_info = json.loads(row.verify_info_json)
    assert verify_info["user_level"] == 4
    assert verify_info["user_bio"] == "兼职刷单"
    assert verify_info["is_new_account"] is True


@pytest.mark.asyncio
async def test_spec_level_01_very_low_level_new_account(isolated_service):
    """SPEC-LEVEL-01: 极低等级新号判定（user_level < 5）"""
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    group_key = "OneBot V11:11001"
    settings = GroupSettings()
    req = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="11001",
        group_key=group_key,
        user_id="3001",
        username="Newbie3",
        user_level=3,
        comment="你好",
    )
    decision = await svc.join_audit.evaluate_request(req, settings)
    assert decision.risk_score == 45
    assert decision.decision == "manual"
    assert any("新号" in r and "3" in r for r in decision.risk_reasons)
    row = await svc.repo.get_join_request(decision.request_id)
    assert row is not None
    verify_info = json.loads(row.verify_info_json)
    assert verify_info["is_new_account"] is True


@pytest.mark.asyncio
async def test_spec_level_02_low_level_new_account(isolated_service):
    """SPEC-LEVEL-02: 低等级新号判定（5 <= user_level < 10）"""
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    group_key = "OneBot V11:11002"
    settings = GroupSettings()
    req = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="11002",
        group_key=group_key,
        user_id="3002",
        username="Newbie8",
        user_level=8,
        comment="你好",
    )
    decision = await svc.join_audit.evaluate_request(req, settings)
    assert decision.risk_score == 30
    assert any("低等级新号（Lv.8 < 10）" in r for r in decision.risk_reasons)
    row = await svc.repo.get_join_request(decision.request_id)
    assert row is not None
    verify_info = json.loads(row.verify_info_json)
    assert verify_info["is_new_account"] is True

    # 叠加官方风险提示 (+45 -> 75 >= 40) 触发人工审核
    req_combined = req.model_copy(update={"user_id": "3003", "risk_tips": "账号异常"})
    d_combined = await svc.join_audit.evaluate_request(req_combined, settings)
    assert d_combined.risk_score == 75
    assert d_combined.decision == "manual"


@pytest.mark.asyncio
async def test_spec_level_03_moderately_new_and_normal_accounts(isolated_service):
    """SPEC-LEVEL-03: 较新账号（10 <= lv < 16）与普通账号（16 <= lv < 32）"""
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    group_key = "OneBot V11:11003"
    settings = GroupSettings()

    req_12 = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="11003",
        group_key=group_key,
        user_id="3012",
        user_level=12,
        comment="你好",
    )
    d_12 = await svc.join_audit.evaluate_request(req_12, settings)
    assert d_12.risk_score == 15
    row_12 = await svc.repo.get_join_request(d_12.request_id)
    assert row_12 is not None
    assert json.loads(row_12.verify_info_json)["is_new_account"] is False

    req_20 = req_12.model_copy(update={"user_id": "3020", "user_level": 20})
    d_20 = await svc.join_audit.evaluate_request(req_20, settings)
    assert d_20.risk_score == 0
    row_20 = await svc.repo.get_join_request(d_20.request_id)
    assert row_20 is not None
    assert json.loads(row_20.verify_info_json)["is_new_account"] is False


@pytest.mark.asyncio
async def test_spec_level_04_veteran_account_discount_and_hard_reject_guard(
    isolated_service,
):
    """SPEC-LEVEL-04: 高活跃老号加信誉/降风险（user_level >= 32）且不绕过硬性拒绝"""
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    group_key = "OneBot V11:11004"
    settings = GroupSettings()
    settings.join_audit.auto_reject_empty_comment = True
    settings.join_audit.reject_keywords = ["刷单"]

    # (a) 空附言 (+50) 经老号减风险 (-10) -> 40
    req_empty = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="11004",
        group_key=group_key,
        user_id="3045",
        user_level=45,
        comment="",
    )
    d_empty = await svc.join_audit.evaluate_request(req_empty, settings)
    assert d_empty.risk_score == 40

    # (b) 命中硬性拒绝关键词 (+80) 不得减分 -> >= 80, decision == "reject"
    req_hard = req_empty.model_copy(update={"user_id": "3046", "comment": "兼职刷单"})
    d_hard = await svc.join_audit.evaluate_request(req_hard, settings)
    assert d_hard.risk_score >= 80
    assert d_hard.decision == "reject"


@pytest.mark.asyncio
async def test_spec_level_05_missing_level_or_disabled_check_zero_impact(
    isolated_service,
):
    """SPEC-LEVEL-05: 等级缺失（user_level is None）或关闭等级检查时零影响"""
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    group_key = "OneBot V11:11005"

    # (a) user_level is None + risk_tips -> 45（与既有行为完全一致）
    s_default = GroupSettings()
    req_none = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="11005",
        group_key=group_key,
        user_id="3050",
        user_level=None,
        risk_tips="异常",
        comment="你好",
    )
    d_none = await svc.join_audit.evaluate_request(req_none, s_default)
    assert d_none.risk_score == 45

    # (b) enable_level_check = False 时，即使 user_level=2 也不加分
    s_disabled = GroupSettings()
    s_disabled.join_audit.enable_level_check = False
    req_low = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="11005",
        group_key=group_key,
        user_id="3051",
        user_level=2,
        comment="你好",
    )
    d_disabled = await svc.join_audit.evaluate_request(req_low, s_disabled)
    assert d_disabled.risk_score == 0


@pytest.mark.asyncio
async def test_spec_level_06_user_bio_reject_keywords(isolated_service):
    """SPEC-LEVEL-06: 用户签名/Bio 命中拒绝关键词"""
    from nonebot_plugin_group_management.adapters.base import NormalizedJoinRequest
    from nonebot_plugin_group_management.storage.schemas import GroupSettings

    svc = isolated_service
    group_key = "OneBot V11:11006"
    settings = GroupSettings()
    settings.join_audit.reject_keywords = ["刷单", "代练"]

    req = NormalizedJoinRequest(
        adapter_name="OneBot V11",
        bot_self_id="1",
        group_id="11006",
        group_key=group_key,
        user_id="3060",
        user_level=20,
        comment="想进群学习",
        user_bio="专业兼职刷单日结",
    )
    decision = await svc.join_audit.evaluate_request(req, settings)
    assert decision.risk_score >= 80
    assert decision.decision == "reject"
    assert any("拒绝关键词" in r for r in decision.risk_reasons)
