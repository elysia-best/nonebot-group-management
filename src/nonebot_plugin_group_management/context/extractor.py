import time
from typing import Any, Generic, TypeVar
from dataclasses import dataclass

from nonebot import logger, get_driver
from nonebot.adapters import Bot, Event
from nonebot_plugin_uninfo import Session, get_session

from .models import RoleLevel, UserProfile, UnifiedContext, make_group_key
from ..config import get_config

_K = TypeVar("_K")
_V = TypeVar("_V")


@dataclass(frozen=True)
class QQMemberMeta:
    """QQ 官方群成员元数据缓存项"""

    username: str = ""
    role: RoleLevel = RoleLevel.MEMBER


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


class _TTLCache(Generic[_K, _V]):
    """轻量级内存 TTL 缓存（供 QQ 群名与群成员信息复用）"""

    def __init__(self, max_size: int = 4096) -> None:
        self._max_size = max_size
        self._store: dict[_K, tuple[_V, float]] = {}

    def get(self, key: _K) -> _V | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if time.monotonic() >= expires_at:
            self._store.pop(key, None)
            return None
        return value

    def set(self, key: _K, value: _V, ttl_sec: int) -> None:
        if len(self._store) > self._max_size:
            now = time.monotonic()
            self._store = {k: v for k, v in self._store.items() if v[1] > now}
        self._store[key] = (value, time.monotonic() + max(ttl_sec, 1))

    def clear(self) -> None:
        self._store.clear()


_role_cache = RoleCache()
_qq_member_cache: _TTLCache[tuple[str, str, str], QQMemberMeta] = _TTLCache()
_qq_username_cache: _TTLCache[tuple[str, str, str], str] = _TTLCache()
_qq_group_name_cache: _TTLCache[tuple[str, str], str] = _TTLCache()
_user_profile_cache: _TTLCache[tuple[str, str], UserProfile] = _TTLCache()


def clear_role_cache() -> None:
    _role_cache.clear()
    _qq_member_cache.clear()
    _qq_username_cache.clear()
    _qq_group_name_cache.clear()
    _user_profile_cache.clear()


def cache_qq_member_username(
    bot_self_id: str, group_id: str, user_id: str, username: str
) -> None:
    """缓存事件或入群申请中已获得的 QQ 成员昵称，供无 get_group_member 权限时兜底"""
    clean = str(username or "").strip()
    if not group_id or not user_id or not clean or clean == user_id:
        return
    ttl = get_config().gm_qq_role_cache_ttl_sec
    _qq_username_cache.set((str(bot_self_id), str(group_id), str(user_id)), clean, ttl)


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


def _parse_user_level(value: Any) -> int | None:
    """规范化用户等级（存在时转 int，负数或非法值返回 None）"""
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    if parsed < 0:
        return None
    return parsed


async def resolve_user_profile(bot: Bot, user_id: str) -> UserProfile:
    """查询并缓存扩展用户画像（昵称、等级、签名），仅 OneBot V11 支持，失败安全降级"""
    try:
        adapter_name = bot.adapter.get_name()
    except Exception:
        adapter_name = ""
    if adapter_name != "OneBot V11":
        return UserProfile()

    cache_key = (str(bot.self_id), str(user_id))
    cached = _user_profile_cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        uid_int = int(user_id)
    except (TypeError, ValueError):
        return UserProfile()

    try:
        raw = await bot.call_api(
            "get_stranger_info", user_id=uid_int, no_cache=False
        )
    except Exception as exc:
        logger.debug(f"OneBot V11 用户画像查询失败({user_id}): {exc}")
        return UserProfile()

    if not isinstance(raw, dict):
        return UserProfile()

    nickname = str(raw.get("nickname") or "").strip()
    raw_level = raw.get("qqLevel")
    if raw_level is None:
        raw_level = raw.get("level")
    level = _parse_user_level(raw_level)

    bio = ""
    for key in ("long_nick", "personal_note", "sign", "bio"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            bio = val.strip()
            break

    profile = UserProfile(nickname=nickname, level=level, bio=bio)
    ttl = get_config().gm_qq_role_cache_ttl_sec
    _user_profile_cache.set(cache_key, profile, ttl)
    return profile


async def resolve_qq_group_name(bot: Bot, group_id: str) -> str:
    """查询并缓存 QQ 官方群名称（失败时安全返回空字符串）"""
    if not group_id:
        return ""
    cache_key = (str(bot.self_id), group_id)
    cached = _qq_group_name_cache.get(cache_key)
    if cached is not None:
        return cached

    get_group_info = getattr(bot, "get_group_info", None)
    if get_group_info is None:
        return ""
    try:
        info = await get_group_info(group_id=group_id)
        group_name = str(getattr(info, "group_name", "") or "").strip()
    except Exception as exc:
        logger.debug(f"QQ 群信息查询失败 ({group_id}): {exc}")
        return ""

    if group_name:
        ttl = get_config().gm_qq_role_cache_ttl_sec
        _qq_group_name_cache.set(cache_key, group_name, ttl)
    return group_name


async def resolve_qq_member_info(bot: Bot, group_id: str, user_id: str) -> QQMemberMeta:
    """查询并缓存 QQ 官方群成员昵称与角色（失败时安全降级）"""
    if not group_id or not user_id:
        return QQMemberMeta()
    cache_key = (str(bot.self_id), group_id, user_id)
    cached = _qq_member_cache.get(cache_key)
    if cached is not None:
        return cached

    fallback_name = _qq_username_cache.get(cache_key) or ""
    get_member = getattr(bot, "get_group_member", None)
    if get_member is None:
        return QQMemberMeta(username=fallback_name)
    try:
        info = await get_member(group_openid=group_id, member_openid=user_id)
        raw_role = getattr(info, "member_role", None)
        raw_name = str(getattr(info, "username", "") or "").strip()
        if raw_name and raw_name != user_id:
            cache_qq_member_username(str(bot.self_id), group_id, user_id, raw_name)
        meta = QQMemberMeta(
            username=raw_name or fallback_name,
            role=_map_role_id(raw_role),
        )
    except Exception as exc:
        logger.debug(f"QQ 群成员信息查询失败 ({group_id}/{user_id}): {exc}")
        return QQMemberMeta(username=fallback_name)

    ttl = get_config().gm_qq_role_cache_ttl_sec
    _qq_member_cache.set(cache_key, meta, ttl)
    _role_cache.set(str(bot.self_id), group_id, user_id, meta.role, ttl)
    return meta


async def _resolve_qq_group_role(bot: Bot, group_id: str, user_id: str) -> RoleLevel:
    cached = _role_cache.get(str(bot.self_id), group_id, user_id)
    if cached is not None:
        return cached
    meta = await resolve_qq_member_info(bot, group_id, user_id)
    return meta.role


def _extract_qq_event_username(event: Event) -> str:
    username = str(getattr(event, "username", "") or "").strip()
    if username:
        return username
    author = getattr(event, "author", None)
    if author is not None:
        return str(getattr(author, "username", "") or "").strip()
    return ""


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
    username = _extract_qq_event_username(event)
    if not user_id:
        author = getattr(event, "author", None)
        if author is not None:
            user_id = getattr(author, "member_openid", None) or getattr(
                author, "id", None
            )
    if not user_id:
        return None
    return str(group_id), "", str(user_id), username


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

    # QQ 官方群聊事件与 uninfo 通常缺少群名/昵称/角色，按需查官方 API 并缓存
    if adapter_name == "QQ":
        if not group_name or group_name == group_id:
            resolved_group_name = await resolve_qq_group_name(bot, group_id)
            if resolved_group_name:
                group_name = resolved_group_name

        if not user_name or user_name == user_id:
            event_username = _extract_qq_event_username(event)
            if event_username and event_username != user_id:
                user_name = event_username

        author_role = getattr(getattr(event, "author", None), "member_role", None)
        if role_level == RoleLevel.MEMBER and author_role:
            role_level = _map_role_id(author_role)

        event_type = ""
        try:
            event_type = event.get_type()
        except Exception:
            event_type = str(getattr(event, "post_type", ""))
        event_name = ""
        try:
            event_name = event.get_event_name()
        except Exception:
            event_name = ""

        need_name = not user_name or user_name == user_id
        need_role = (
            role_level == RoleLevel.MEMBER
            and not is_superuser(user_id)
            and (event_type == "message" or event_name == "INTERACTION_CREATE")
        )
        if need_name or need_role:
            meta = await resolve_qq_member_info(bot, group_id, user_id)
            if need_name and meta.username:
                user_name = meta.username
            if role_level == RoleLevel.MEMBER and meta.role != RoleLevel.MEMBER:
                role_level = meta.role

        if user_name and user_name != user_id:
            cache_qq_member_username(bot_self_id, group_id, user_id, user_name)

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
