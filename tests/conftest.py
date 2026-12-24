import os
from pathlib import Path

import pytest
import nonebot
from pytest_asyncio import is_async_test
from nonebot.adapters.qq import Adapter as QQAdapter
from nonebot.adapters.onebot.v11 import Adapter as OnebotV11Adapter

if Path(".env.dev").exists():
    os.environ["ENVIRONMENT"] = "dev"
else:
    os.environ["ENVIRONMENT"] = "test"

# 隔离 pytest-xdist 多进程启动时的默认数据库与 Web 凭据文件
os.environ.setdefault("GM_DB_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("GM_WEB_ADMIN_PASSWORD", "test-password-123")
os.environ.setdefault("GM_WEB_SECRET_KEY", "test-secret-key-for-unit-tests")


def pytest_collection_modifyitems(items: list[pytest.Item]):
    pytest_asyncio_tests = (item for item in items if is_async_test(item))
    session_scope_marker = pytest.mark.asyncio(loop_scope="session")
    for async_test in pytest_asyncio_tests:
        async_test.add_marker(session_scope_marker, append=False)


@pytest.fixture(scope="session", autouse=True)
async def after_nonebot_init(after_nonebot_init: None):
    driver = nonebot.get_driver()
    driver.register_adapter(OnebotV11Adapter)
    try:
        driver.register_adapter(QQAdapter)
    except RuntimeError:
        pass
    nonebot.load_from_toml("pyproject.toml")


@pytest.fixture
async def isolated_service():
    """为每个测试提供独立的内存 SQLite 数据库与全新 Service 实例"""
    from nonebot_plugin_group_management.config import Config, set_config_override
    from nonebot_plugin_group_management.context import clear_role_cache
    from nonebot_plugin_group_management.storage import DatabaseManager, set_db
    from nonebot_plugin_group_management.services import (
        GroupManagementService,
        set_service,
    )
    from nonebot_plugin_group_management.web.auth import reset_credentials_cache

    test_cfg = Config(
        gm_db_url="sqlite+aiosqlite:///:memory:",
        gm_web_enable=True,
        gm_web_admin_username="admin",
        gm_web_admin_password="test-password-123",
        gm_web_secret_key="test-secret-key-for-unit-tests",
    )
    set_config_override(test_cfg)
    reset_credentials_cache()
    clear_role_cache()

    db = DatabaseManager("sqlite+aiosqlite:///:memory:")
    await db.init_db()
    set_db(db)

    service = GroupManagementService()
    set_service(service)

    yield service

    await db.close()
    set_db(None)
    set_service(None)
    set_config_override(None)
    reset_credentials_cache()
    clear_role_cache()
