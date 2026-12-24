import re
import unicodedata

from ..storage.schemas import MatchMode, PunishAction, GroupSettings, ViolationResult
from ..storage.repository import GroupManagementRepository

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
_SEPARATOR_RE = re.compile(r"[\s\W_]+", flags=re.UNICODE)


def normalize_text(text: str, *, strip_separators: bool = False) -> str:
    """违禁词匹配前的文本归一化（NFKC 全半角 + 去零宽字符 + 小写折叠）"""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _ZERO_WIDTH_RE.sub("", normalized)
    normalized = normalized.casefold()
    if strip_separators:
        normalized = _SEPARATOR_RE.sub("", normalized)
    return normalized


class BannedWordEngine:
    """违禁词规则评估引擎（平台无关）"""

    def __init__(self, repo: GroupManagementRepository) -> None:
        self.repo = repo

    async def check(
        self,
        group_key: str,
        text: str,
        settings: GroupSettings,
    ) -> ViolationResult | None:
        cfg = settings.banned_words
        if not cfg.enabled or not text.strip():
            return None

        rules = await self.repo.list_banned_words(
            group_key, include_global=True, enabled_only=True
        )
        if not rules:
            return None

        norm_std = normalize_text(text, strip_separators=False)
        norm_fuzzy = (
            normalize_text(text, strip_separators=True)
            if cfg.normalize_fuzzy
            else norm_std
        )

        for rule in rules:
            mode = rule.match_mode
            pattern = rule.pattern
            matched = False

            if mode == MatchMode.EXACT.value:
                target = normalize_text(pattern, strip_separators=False).strip()
                matched = bool(target) and norm_std.strip() == target
            elif mode == MatchMode.CONTAINS.value:
                target = normalize_text(pattern, strip_separators=False)
                matched = bool(target) and target in norm_std
            elif mode == MatchMode.FUZZY.value:
                target = normalize_text(pattern, strip_separators=True)
                matched = bool(target) and target in norm_fuzzy
            elif mode == MatchMode.REGEX.value:
                try:
                    matched = (
                        re.search(pattern, norm_std, flags=re.IGNORECASE) is not None
                    )
                except re.error:
                    matched = False

            if matched:
                action = (
                    PunishAction(rule.action_override)
                    if rule.action_override
                    else cfg.default_action
                )
                mute_sec = (
                    rule.mute_duration_sec
                    if rule.mute_duration_sec is not None
                    else cfg.mute_duration_sec
                )
                return ViolationResult(
                    source="banned_word",
                    rule_id=rule.id,
                    reason=f"命中违禁词规则「{pattern}」",
                    matched_text=pattern,
                    action=action,
                    delete_message=cfg.delete_message,
                    mute_duration_sec=mute_sec,
                )
        return None
