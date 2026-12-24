import time
from typing import Any

from nonebot import logger, get_driver
from nonebot.adapters import Bot, Event
from nonebot_plugin_uninfo import Session, get_session

from .models import RoleLevel, UnifiedContext, make_group_key
from ..config import get_config


class RoleCache:
    """QQ 官方等适配器群成员角色内存 TTL 缓存"""

    def __init__(self) -> None:
        self._store: dict[tuple[str, str, str], tuple[RoleLevel, float]] = {}

    def get(self, bot_self_id: str, group_id: str, user_id: str) -> RoleLevel | None:
        key = (bot_self_id, group_id, user_id)
        entry = self._store.get(key)
        if entry is None:
            return None
        role, expires_at = entry
        if time.monotonic() >= expires_at:
            self._store.pop(key, None)
            return None
        return role

    def set(
        self,
        bot_self_id: str,
        group_id: str,
        user_id: str,
        role: RoleLevel,
        ttl_sec: int,
    ) -> None:
        if len(self._store) > 4096:
            now = time.monotonic()
            self._store = {k: v for k, v in self._store.items() if v[1] > now}
        self._store[(bot_self_id, group_id, user_id)] = (
            role,
            time.monotonic() + max(ttl_sec, 1),
        )

    def clear(self) -> None:
        self._store.clear()


_role_cache = RoleCache()


def clear_role_cache() -> None:
    _role_cache.clear()


def is_superuser(user_id: str) -> bool:
    if not user_id:
        return False
    try:
        superusers = get_driver().config.superusers
    except ValueError:
        return False
    return user_id in superusers


def _map_role_id(role_id: str | None) -> RoleLevel:
    if not role_id:
        return RoleLevel.MEMBER
    upper = role_id.upper()
    if upper in ("OWNER",):
        return RoleLevel.OWNER
    if upper in ("ADMINISTRATOR", "ADMIN", "CHANNEL_ADMINISTRATOR"):
        return RoleLevel.ADMIN
    return RoleLevel.MEMBER


def _extract_plain_text_and_mentions(event: Event) -> tuple[str, int]:
    text = ""
    mentions = 0
    try:
        msg = event.get_message()
        text = msg.extract_plain_text().strip()
        for seg in msg:
            seg_type = getattr(seg, "type", "")
            if seg_type in ("at", "mention_user", "mention_everyone"):
                mentions += 1
    except Exception:
        content = getattr(event, "content", None)
        if isinstance(content, str):
            text = content.strip()
        qq_mentions = getattr(event, "mentions", None)
        if isinstance(qq_mentions, list):
            mentions = len(qq_mentions)
    return text, mentions


def _extract_message_id(event: Event) -> str | None:
    for attr in ("message_id", "id"):
        val = getattr(event, attr, None)
        if val is not None and str(val):
            return str(val)
    return None


def _extract_event_id(event: Event) -> str | None:
    val = getattr(event, "event_id", None)
    if val is not None and str(val):
        return str(val)
    return None


async def _resolve_qq_group_role(bot: Bot, group_id: str, user_id: str) -> RoleLevel:
    cached = _role_cache.get(str(bot.self_id), group_id, user_id)
    if cached is not None:
        return cached
    get_member = getattr(bot, "get_group_member", None)
    if get_member is None:
        return RoleLevel.MEMBER
    try:
        info = await get_member(group_openid=group_id, member_openid=user_id)
        raw_role = getattr(info, "member_role", None)
        role = _map_role_id(raw_role)
    except Exception as exc:
        logger.debug(f"QQ 群成员角色查询失败 ({group_id}/{user_id}): {exc}")
        return RoleLevel.MEMBER
    ttl = get_config().gm_qq_role_cache_ttl_sec
    _role_cache.set(str(bot.self_id), group_id, user_id, role, ttl)
    return role


def _extract_qq_fallback(
    bot: Bot, event: Event, adapter_name: str
) -> tuple[str, str, str, str] | None:
    """补充 nonebot-plugin-uninfo 0.10.1 尚未覆盖的 QQ 官方群事件"""
    group_id = getattr(event, "group_openid", None)
    if not group_id:
        return None

    user_id = getattr(event, "member_openid", None) or getattr(
        event, "group_member_openid", None
    )
    username = getattr(event, "username", "") or ""
    if not user_id:
        author = getattr(event, "author", None)
        if author is not None:
            user_id = getattr(author, "member_openid", None) or getattr(
                author, "id", None
            )
            username = username or getattr(author, "username", "") or ""
    if not user_id:
        return None
    return str(group_id), "", str(user_id), str(username)


async def extract_context(bot: Bot, event: Event) -> UnifiedContext | None:
    """从任意群事件构建 UnifiedContext（非群事件返回 None）"""
    adapter_name = bot.adapter.get_name()
    bot_self_id = str(bot.self_id)

    uninfo_session: Session | None = None
    try:
        uninfo_session = await get_session(bot, event)
    except Exception:
        uninfo_session = None

    group_id = ""
    group_name = ""
    user_id = ""
    user_name = ""
    role_level = RoleLevel.MEMBER

    if uninfo_session is not None and uninfo_session.scene.is_group:
        group_id = str(uninfo_session.scene.id)
        group_name = uninfo_session.scene.name or ""
        user_id = str(uninfo_session.user.id)
        member = uninfo_session.member
        if member is not None:
            user_name = (
                member.nick
                or uninfo_session.user.name
                or uninfo_session.user.nick
                or ""
            )
            if member.role is not None:
                role_level = _map_role_id(member.role.id)
        else:
            user_name = uninfo_session.user.name or uninfo_session.user.nick or ""
    elif adapter_name == "QQ":
        qq_info = _extract_qq_fallback(bot, event, adapter_name)
        if qq_info is None:
            return None
        group_id, group_name, user_id, user_name = qq_info
    else:
        # 通用属性回退（适配部分未完整接入 uninfo 的测试事件）
        raw_gid = getattr(event, "group_id", None)
        if raw_gid is None:
            return None
        group_id = str(raw_gid)
        raw_uid = getattr(event, "user_id", None)
        if raw_uid is None:
            return None
        user_id = str(raw_uid)
        sender: Any = getattr(event, "sender", None)
        if sender is not None:
            user_name = (
                getattr(sender, "card", "") or getattr(sender, "nickname", "") or ""
            )
            role_level = _map_role_id(getattr(sender, "role", None))

    if not group_id or not user_id:
        return None

    # QQ 官方群聊目前 uninfo 不填充 member.role，
    # 优先读取 author.member_role，否则带缓存查询
    event_type = ""
    try:
        event_type = event.get_type()
    except Exception:
        event_type = str(getattr(event, "post_type", ""))
    if (
        adapter_name == "QQ"
        and role_level == RoleLevel.MEMBER
        and not is_superuser(user_id)
        and event_type == "message"
    ):
        author_role = getattr(getattr(event, "author", None), "member_role", None)
        if author_role:
            role_level = _map_role_id(author_role)
        else:
            role_level = await _resolve_qq_group_role(bot, group_id, user_id)

    if is_superuser(user_id):
        role_level = RoleLevel.SUPERUSER

    plain_text, mention_count = _extract_plain_text_and_mentions(event)
    message_id = _extract_message_id(event)
    event_id = _extract_event_id(event)

    return UnifiedContext(
        adapter_name=adapter_name,
        bot_self_id=bot_self_id,
        group_id=group_id,
        group_key=make_group_key(adapter_name, group_id),
        group_name=group_name,
        user_id=user_id,
        user_name=user_name or user_id,
        role_level=role_level,
        message_id=message_id,
        event_id=event_id,
        plain_text=plain_text,
        mention_count=mention_count,
        raw_event=event,
        uninfo_session=uninfo_session,
    )
