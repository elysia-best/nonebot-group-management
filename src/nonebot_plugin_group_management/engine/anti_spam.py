import re
import time
from difflib import SequenceMatcher
from collections import deque
from urllib.parse import urlparse

from .banned_words import normalize_text
from ..storage.schemas import GroupSettings, ViolationResult

_URL_RE = re.compile(
    r"(https?://[^\s<>\"']+|www\.[^\s<>\"']+|\b[a-zA-Z0-9-]+\.(?:com|cn|net|org|io|top|xyz|cc|vip|app|me|co|link|shop|gg|tk|ml)(?:/[^\s<>\"']*)?)",
    flags=re.IGNORECASE,
)


class SlidingWindowTracker:
    """轻量内存滑动窗口与新成员观察期跟踪器"""

    def __init__(self, max_history_per_user: int = 40) -> None:
        self._max_history = max_history_per_user
        self._timestamps: dict[tuple[str, str], deque[float]] = {}
        self._messages: dict[tuple[str, str], deque[tuple[float, str]]] = {}
        self._joined_at: dict[tuple[str, str], float] = {}

    def record_member_join(
        self, group_key: str, user_id: str, now: float | None = None
    ) -> None:
        ts = now if now is not None else time.monotonic()
        self._joined_at[(group_key, user_id)] = ts

    def is_new_member(
        self,
        group_key: str,
        user_id: str,
        strict_minutes: int,
        now: float | None = None,
    ) -> bool:
        if strict_minutes <= 0:
            return False
        joined = self._joined_at.get((group_key, user_id))
        if joined is None:
            return False
        ts = now if now is not None else time.monotonic()
        if ts - joined <= strict_minutes * 60:
            return True
        self._joined_at.pop((group_key, user_id), None)
        return False

    def record_and_get(
        self,
        group_key: str,
        user_id: str,
        normalized_text: str,
        now: float,
        flood_window_sec: int,
        repeat_window_sec: int,
    ) -> tuple[int, list[str]]:
        key = (group_key, user_id)
        ts_q = self._timestamps.setdefault(key, deque(maxlen=self._max_history))
        msg_q = self._messages.setdefault(key, deque(maxlen=self._max_history))

        ts_q.append(now)
        while ts_q and now - ts_q[0] > flood_window_sec:
            ts_q.popleft()

        if normalized_text:
            msg_q.append((now, normalized_text))
        while msg_q and now - msg_q[0][0] > repeat_window_sec:
            msg_q.popleft()

        recent_msgs = [m for _, m in msg_q]
        return len(ts_q), recent_msgs

    def clear_user(self, group_key: str, user_id: str) -> None:
        key = (group_key, user_id)
        self._timestamps.pop(key, None)
        self._messages.pop(key, None)
        self._joined_at.pop(key, None)

    def clear(self) -> None:
        self._timestamps.clear()
        self._messages.clear()
        self._joined_at.clear()


def _extract_host(raw_url: str) -> str:
    candidate = (
        raw_url
        if raw_url.lower().startswith(("http://", "https://"))
        else f"http://{raw_url}"
    )
    try:
        host = urlparse(candidate).hostname or ""
    except ValueError:
        return ""
    return host.lower().removeprefix("www.")


def _host_allowed(host: str, whitelist: list[str]) -> bool:
    if not host:
        return True
    for allowed in whitelist:
        clean = allowed.strip().lower().removeprefix("www.")
        if not clean:
            continue
        if host == clean or host.endswith(f".{clean}"):
            return True
    return False


class AntiSpamEngine:
    """反垃圾检测引擎（高频刷屏 / 复读 / 外链 / 超长文本 / 艾特轰炸 / 新成员严格期）"""

    def __init__(self, tracker: SlidingWindowTracker | None = None) -> None:
        self.tracker = tracker or SlidingWindowTracker()

    def record_member_join(
        self, group_key: str, user_id: str, now: float | None = None
    ) -> None:
        self.tracker.record_member_join(group_key, user_id, now=now)

    def check(
        self,
        group_key: str,
        user_id: str,
        text: str,
        mention_count: int,
        settings: GroupSettings,
        now: float | None = None,
    ) -> ViolationResult | None:
        cfg = settings.anti_spam
        if not cfg.enabled:
            return None

        ts = now if now is not None else time.monotonic()
        is_new = self.tracker.is_new_member(
            group_key, user_id, cfg.new_member_strict_minutes, now=ts
        )

        # 1. 超长文本
        if cfg.max_message_length > 0 and len(text) > cfg.max_message_length:
            return ViolationResult(
                source="anti_spam",
                reason=f"消息过长（{len(text)} > {cfg.max_message_length}）",
                action=cfg.action,
                delete_message=cfg.delete_message,
                mute_duration_sec=cfg.mute_duration_sec,
            )

        # 2. 恶意艾特轰炸
        if cfg.max_mentions > 0 and mention_count > cfg.max_mentions:
            return ViolationResult(
                source="anti_spam",
                reason=f"单条消息 @ 人数过多（{mention_count} > {cfg.max_mentions}）",
                action=cfg.action,
                delete_message=cfg.delete_message,
                mute_duration_sec=cfg.mute_duration_sec,
            )

        # 3. 外链/引流链接（新成员观察期内即使全局未开也可更严格拦截）
        if cfg.block_links or is_new:
            for match in _URL_RE.finditer(text):
                raw_url = match.group(0)
                host = _extract_host(raw_url)
                if not _host_allowed(host, cfg.link_whitelist):
                    if cfg.block_links or is_new:
                        label = (
                            "新成员禁止发送外链"
                            if is_new and not cfg.block_links
                            else "禁止发送未授权外链"
                        )
                        return ViolationResult(
                            source="anti_spam",
                            reason=f"{label}：{host or raw_url}",
                            matched_text=raw_url,
                            action=cfg.action,
                            delete_message=cfg.delete_message,
                            mute_duration_sec=cfg.mute_duration_sec,
                        )

        norm = normalize_text(text, strip_separators=True)
        flood_count, recent_msgs = self.tracker.record_and_get(
            group_key=group_key,
            user_id=user_id,
            normalized_text=norm,
            now=ts,
            flood_window_sec=cfg.flood_window_sec,
            repeat_window_sec=cfg.repeat_window_sec,
        )

        # 4. 高频刷屏（新成员阈值收紧一半，至少为 2）
        if cfg.flood_enabled:
            threshold = cfg.flood_max_messages
            if is_new:
                threshold = max(2, threshold // 2)
            if flood_count > threshold:
                return ViolationResult(
                    source="anti_spam",
                    reason=(
                        f"刷屏频率过高（{cfg.flood_window_sec}秒内 "
                        f"{flood_count} 条，阈值 {threshold}）"
                    ),
                    action=cfg.action,
                    delete_message=cfg.delete_message,
                    mute_duration_sec=cfg.mute_duration_sec,
                )

        # 5. 重复/高相似消息刷屏
        if cfg.repeat_enabled and norm:
            similar_hits = 0
            for prev in recent_msgs:
                if (
                    prev == norm
                    or SequenceMatcher(None, prev, norm).ratio()
                    >= cfg.repeat_similarity
                ):
                    similar_hits += 1
            repeat_threshold = cfg.repeat_max_count
            if is_new:
                repeat_threshold = max(2, repeat_threshold - 1)
            if similar_hits >= repeat_threshold:
                return ViolationResult(
                    source="anti_spam",
                    reason=(
                        f"重复/相似消息刷屏（{cfg.repeat_window_sec}秒内 "
                        f"{similar_hits} 次）"
                    ),
                    matched_text=text[:60],
                    action=cfg.action,
                    delete_message=cfg.delete_message,
                    mute_duration_sec=cfg.mute_duration_sec,
                )

        return None
