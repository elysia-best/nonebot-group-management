from nonebot import get_driver, get_plugin_config
from pydantic import Field, BaseModel


class Config(BaseModel):
    """插件全局配置（.env 中使用 gm_ 前缀字段）"""

    gm_db_url: str | None = Field(
        default=None,
        description="SQLAlchemy 异步数据库 URL；留空时默认使用 localstore 下的 SQLite",
    )
    gm_web_enable: bool = Field(
        default=True,
        description="是否启用内置 Web 管理后台（需要 FastAPI Driver）",
    )
    gm_web_path: str = Field(
        default="/gm-admin",
        description="Web 管理后台挂载路径前缀",
    )
    gm_web_admin_username: str = Field(
        default="admin",
        description="Web 管理后台管理员用户名",
    )
    gm_web_admin_password: str = Field(
        default="",
        description="Web 管理后台管理员密码；留空时首次启动自动生成并持久化",
    )
    gm_web_secret_key: str = Field(
        default="",
        description="HMAC-SHA256 会话与验证按钮签名密钥；留空时自动生成并持久化",
    )
    gm_web_token_expire_hours: int = Field(
        default=24,
        ge=1,
        description="Web 管理后台登录 Token 有效期（小时）",
    )
    gm_web_cors_origins: list[str] = Field(
        default_factory=list,
        description="Web 管理后台允许的 CORS 来源列表（开发环境用）",
    )
    gm_audit_log_retention_days: int = Field(
        default=30,
        ge=1,
        description="审计日志保留天数",
    )
    gm_qq_role_cache_ttl_sec: int = Field(
        default=300,
        ge=10,
        description="QQ 官方群成员角色缓存 TTL（秒）",
    )
    gm_verify_sweep_interval_sec: int = Field(
        default=10,
        ge=3,
        description="入群后验证超时轮询间隔（秒）",
    )


_config_override: Config | None = None


def get_config() -> Config:
    """获取当前插件配置（支持测试覆写）"""
    if _config_override is not None:
        return _config_override
    return get_plugin_config(Config)


def set_config_override(config: Config | None) -> None:
    """测试辅助：覆写或还原插件配置"""
    global _config_override
    _config_override = config


def get_global_config():
    return get_driver().config


def get_bot_nickname() -> str:
    return next(iter(get_driver().config.nickname), "")
