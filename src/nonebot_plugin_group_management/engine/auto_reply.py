import re
import json
import time

from ..storage.schemas import AutoReplyMatch, ReplyMatchMode
from ..storage.repository import GroupManagementRepository


def _safe_render_reply(
    template: str,
    *,
    user_name: str,
    user_id: str,
    group_name: str,
    group_id: str,
    regex_groups: tuple[str, ...] = (),
) -> str:
    rendered = template
    replacements = {
        "{user_name}": user_name,
        "{user_id}": user_id,
        "{group_name}": group_name or group_id,
        "{group_id}": group_id,
    }
    for key, val in replacements.items():
        rendered = rendered.replace(key, val)
    for idx, val in enumerate(regex_groups, start=1):
        rendered = rendered.replace(f"{{{idx}}}", val or "")
    return rendered


class AutoReplyEngine:
    """关键词自动回复引擎（支持精确/包含/前缀/正则 + 优先级 + 规则冷却）"""

    def __init__(self, repo: GroupManagementRepository) -> None:
        self.repo = repo
        self._cooldowns: dict[tuple[str, int], float] = {}

    def clear_cooldowns(self) -> None:
        self._cooldowns.clear()

    async def match(
        self,
        group_key: str,
        text: str,
        *,
        user_name: str = "",
        user_id: str = "",
        group_name: str = "",
        group_id: str = "",
        now: float | None = None,
    ) -> AutoReplyMatch | None:
        stripped = text.strip()
        if not stripped:
            return None

        rules = await self.repo.list_auto_replies(
            group_key, include_global=True, enabled_only=True
        )
        if not rules:
            return None

        ts = now if now is not None else time.monotonic()
        lowered = stripped.casefold()

        for rule in rules:
            try:
                triggers: list[str] = json.loads(rule.triggers_json or "[]")
            except json.JSONDecodeError:
                continue
            if not triggers:
                continue

            mode = rule.match_mode
            matched_groups: tuple[str, ...] = ()
            matched = False

            for trigger in triggers:
                t = trigger.strip()
                if not t:
                    continue
                if mode == ReplyMatchMode.EXACT.value:
                    if lowered == t.casefold():
                        matched = True
                        break
                elif mode == ReplyMatchMode.CONTAINS.value:
                    if t.casefold() in lowered:
                        matched = True
                        break
                elif mode == ReplyMatchMode.PREFIX.value:
                    if lowered.startswith(t.casefold()):
                        matched = True
                        break
                elif mode == ReplyMatchMode.REGEX.value:
                    try:
                        m = re.search(t, stripped, flags=re.IGNORECASE)
                    except re.error:
                        continue
                    if m is not None:
                        matched = True
                        matched_groups = tuple(g or "" for g in m.groups())
                        break

            if not matched:
                continue

            cooldown_key = (group_key, rule.id)
            last_ts = self._cooldowns.get(cooldown_key, 0.0)
            if (
                rule.cooldown_sec > 0
                and last_ts > 0
                and ts - last_ts < rule.cooldown_sec
            ):
                return None

            self._cooldowns[cooldown_key] = ts
            reply_text = _safe_render_reply(
                rule.reply_template,
                user_name=user_name or user_id,
                user_id=user_id,
                group_name=group_name,
                group_id=group_id,
                regex_groups=matched_groups,
            )
            return AutoReplyMatch(
                rule_id=rule.id,
                rule_name=rule.name,
                reply_text=reply_text,
                delete_trigger=bool(rule.delete_trigger),
                auto_delete_sec=int(rule.auto_delete_sec or 0),
            )
        return None
