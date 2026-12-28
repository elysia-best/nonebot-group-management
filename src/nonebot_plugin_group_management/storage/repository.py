import json
from typing import Any, cast
from datetime import datetime, timezone, timedelta

from sqlalchemy import func, delete, select, update
from sqlalchemy.engine import CursorResult

from .models import (
    AuditLogRow,
    AutoReplyRow,
    BlacklistRow,
    AIProviderRow,
    BannedWordRow,
    GroupConfigRow,
    JoinRequestRow,
    MemberWarningRow,
    PendingVerificationRow,
)
from .schemas import GroupSettings
from .database import DatabaseManager, get_db


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _split_group_key(group_key: str) -> tuple[str, str]:
    if ":" in group_key:
        adapter, group_id = group_key.split(":", 1)
        return adapter, group_id
    return "unknown", group_key


def _ensure_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class GroupManagementRepository:
    """封装所有 SQLite 异步 CRUD、分页与统计查询"""

    def __init__(self, db: DatabaseManager | None = None) -> None:
        self._db = db

    @property
    def db(self) -> DatabaseManager:
        return self._db if self._db is not None else get_db()

    # ---------- Group Config ----------

    async def get_or_create_group(
        self,
        group_key: str,
        adapter: str | None = None,
        group_id: str | None = None,
        group_name: str = "",
    ) -> tuple[GroupConfigRow, GroupSettings]:
        parsed_adapter, parsed_group_id = _split_group_key(group_key)
        adapter_val = adapter or parsed_adapter
        group_id_val = group_id or parsed_group_id
        async with self.db.session() as sess:
            row = await sess.get(GroupConfigRow, group_key)
            if row is None:
                default_settings = GroupSettings()
                row = GroupConfigRow(
                    group_key=group_key,
                    adapter=adapter_val,
                    group_id=group_id_val,
                    group_name=group_name,
                    settings_json=default_settings.model_dump_json(),
                )
                sess.add(row)
                await sess.commit()
                await sess.refresh(row)
                return row, default_settings
            changed = False
            if group_name and row.group_name != group_name:
                row.group_name = group_name
                changed = True
            if changed:
                await sess.commit()
                await sess.refresh(row)
            return row, GroupSettings.model_validate_json(row.settings_json or "{}")

    async def upsert_group_meta(
        self,
        group_key: str,
        adapter: str,
        group_id: str,
        group_name: str = "",
    ) -> GroupConfigRow:
        row, _ = await self.get_or_create_group(
            group_key=group_key,
            adapter=adapter,
            group_id=group_id,
            group_name=group_name,
        )
        return row

    async def get_group_settings(self, group_key: str) -> GroupSettings:
        _, settings = await self.get_or_create_group(group_key)
        return settings

    async def update_group_settings(
        self,
        group_key: str,
        settings: GroupSettings,
        group_name: str | None = None,
    ) -> tuple[GroupConfigRow, GroupSettings]:
        parsed_adapter, parsed_group_id = _split_group_key(group_key)
        async with self.db.session() as sess:
            row = await sess.get(GroupConfigRow, group_key)
            if row is None:
                row = GroupConfigRow(
                    group_key=group_key,
                    adapter=parsed_adapter,
                    group_id=parsed_group_id,
                    group_name=group_name or "",
                    settings_json=settings.model_dump_json(),
                )
                sess.add(row)
            else:
                row.settings_json = settings.model_dump_json()
                row.updated_at = _now_utc()
                if group_name is not None:
                    row.group_name = group_name
            await sess.commit()
            await sess.refresh(row)
            return row, settings

    async def list_groups(self) -> list[tuple[GroupConfigRow, GroupSettings]]:
        async with self.db.session() as sess:
            result = await sess.execute(
                select(GroupConfigRow).order_by(GroupConfigRow.group_key.asc())
            )
            rows = result.scalars().all()
            return [
                (r, GroupSettings.model_validate_json(r.settings_json or "{}"))
                for r in rows
            ]

    # ---------- Banned Words ----------

    async def list_banned_words(
        self,
        group_key: str,
        include_global: bool = True,
        enabled_only: bool = False,
    ) -> list[BannedWordRow]:
        async with self.db.session() as sess:
            stmt = select(BannedWordRow)
            if include_global and group_key != "*":
                stmt = stmt.where(BannedWordRow.group_key.in_([group_key, "*"]))
            else:
                stmt = stmt.where(BannedWordRow.group_key == group_key)
            if enabled_only:
                stmt = stmt.where(BannedWordRow.enabled.is_(True))
            stmt = stmt.order_by(BannedWordRow.severity.desc(), BannedWordRow.id.asc())
            return list((await sess.execute(stmt)).scalars().all())

    async def add_banned_word(
        self,
        group_key: str,
        pattern: str,
        match_mode: str = "contains",
        action_override: str | None = None,
        mute_duration_sec: int | None = None,
        severity: int = 1,
        enabled: bool = True,
        created_by: str = "system",
    ) -> BannedWordRow:
        async with self.db.session() as sess:
            row = BannedWordRow(
                group_key=group_key,
                pattern=pattern.strip(),
                match_mode=match_mode,
                action_override=action_override,
                mute_duration_sec=mute_duration_sec,
                severity=severity,
                enabled=enabled,
                created_by=created_by,
            )
            sess.add(row)
            await sess.commit()
            await sess.refresh(row)
            return row

    async def batch_add_banned_words(
        self,
        group_key: str,
        patterns: list[str],
        match_mode: str = "contains",
        action_override: str | None = None,
        mute_duration_sec: int | None = None,
        severity: int = 1,
        created_by: str = "web",
    ) -> list[BannedWordRow]:
        cleaned = [p.strip() for p in patterns if p.strip()]
        if not cleaned:
            return []
        async with self.db.session() as sess:
            existing = set(
                (
                    await sess.execute(
                        select(BannedWordRow.pattern).where(
                            BannedWordRow.group_key == group_key,
                            BannedWordRow.match_mode == match_mode,
                        )
                    )
                )
                .scalars()
                .all()
            )
            created: list[BannedWordRow] = []
            seen: set[str] = set()
            for p in cleaned:
                if p in existing or p in seen:
                    continue
                seen.add(p)
                row = BannedWordRow(
                    group_key=group_key,
                    pattern=p,
                    match_mode=match_mode,
                    action_override=action_override,
                    mute_duration_sec=mute_duration_sec,
                    severity=severity,
                    enabled=True,
                    created_by=created_by,
                )
                sess.add(row)
                created.append(row)
            await sess.commit()
            for row in created:
                await sess.refresh(row)
            return created

    async def update_banned_word(
        self, rule_id: int, **fields: Any
    ) -> BannedWordRow | None:
        async with self.db.session() as sess:
            row = await sess.get(BannedWordRow, rule_id)
            if row is None:
                return None
            for k, v in fields.items():
                if hasattr(row, k):
                    setattr(row, k, v)
            await sess.commit()
            await sess.refresh(row)
            return row

    async def delete_banned_word(
        self, rule_id: int, group_key: str | None = None
    ) -> bool:
        async with self.db.session() as sess:
            row = await sess.get(BannedWordRow, rule_id)
            if row is None:
                return False
            if group_key is not None and row.group_key != group_key:
                return False
            await sess.delete(row)
            await sess.commit()
            return True

    async def clear_banned_words(self, group_key: str) -> int:
        async with self.db.session() as sess:
            res = await sess.execute(
                delete(BannedWordRow).where(BannedWordRow.group_key == group_key)
            )
            await sess.commit()
            return int(cast(CursorResult[Any], res).rowcount or 0)

    # ---------- Auto Replies ----------

    async def list_auto_replies(
        self,
        group_key: str,
        include_global: bool = True,
        enabled_only: bool = False,
    ) -> list[AutoReplyRow]:
        async with self.db.session() as sess:
            stmt = select(AutoReplyRow)
            if include_global and group_key != "*":
                stmt = stmt.where(AutoReplyRow.group_key.in_([group_key, "*"]))
            else:
                stmt = stmt.where(AutoReplyRow.group_key == group_key)
            if enabled_only:
                stmt = stmt.where(AutoReplyRow.enabled.is_(True))
            stmt = stmt.order_by(AutoReplyRow.priority.desc(), AutoReplyRow.id.asc())
            return list((await sess.execute(stmt)).scalars().all())

    async def add_auto_reply(
        self,
        group_key: str,
        name: str,
        triggers: list[str],
        reply_template: str,
        match_mode: str = "contains",
        priority: int = 10,
        cooldown_sec: int = 5,
        delete_trigger: bool = False,
        auto_delete_sec: int = 0,
        enabled: bool = True,
    ) -> AutoReplyRow:
        async with self.db.session() as sess:
            row = AutoReplyRow(
                group_key=group_key,
                name=name.strip(),
                triggers_json=json.dumps(
                    [t.strip() for t in triggers if t.strip()], ensure_ascii=False
                ),
                match_mode=match_mode,
                reply_template=reply_template,
                priority=priority,
                cooldown_sec=cooldown_sec,
                delete_trigger=delete_trigger,
                auto_delete_sec=auto_delete_sec,
                enabled=enabled,
            )
            sess.add(row)
            await sess.commit()
            await sess.refresh(row)
            return row

    async def update_auto_reply(
        self, rule_id: int, **fields: Any
    ) -> AutoReplyRow | None:
        async with self.db.session() as sess:
            row = await sess.get(AutoReplyRow, rule_id)
            if row is None:
                return None
            if "triggers" in fields and fields["triggers"] is not None:
                row.triggers_json = json.dumps(
                    [t.strip() for t in fields.pop("triggers") if t.strip()],
                    ensure_ascii=False,
                )
            for k, v in fields.items():
                if hasattr(row, k):
                    setattr(row, k, v)
            await sess.commit()
            await sess.refresh(row)
            return row

    async def delete_auto_reply(
        self, rule_id: int, group_key: str | None = None
    ) -> bool:
        async with self.db.session() as sess:
            row = await sess.get(AutoReplyRow, rule_id)
            if row is None:
                return False
            if group_key is not None and row.group_key != group_key:
                return False
            await sess.delete(row)
            await sess.commit()
            return True

    # ---------- Join Requests ----------

    async def create_join_request(
        self,
        *,
        group_key: str,
        adapter: str,
        bot_self_id: str,
        group_id: str,
        user_id: str,
        username: str = "",
        request_token: str = "",
        sub_type: str = "add",
        comment: str = "",
        verify_info: dict[str, Any] | None = None,
        risk_score: int = 0,
        risk_reasons: list[str] | None = None,
        status: str = "pending",
        decided_by: str | None = None,
        decide_reason: str | None = None,
    ) -> JoinRequestRow:
        now = _now_utc()
        async with self.db.session() as sess:
            row = JoinRequestRow(
                group_key=group_key,
                adapter=adapter,
                bot_self_id=bot_self_id,
                group_id=group_id,
                user_id=user_id,
                username=username,
                request_token=request_token,
                sub_type=sub_type,
                comment=comment,
                verify_info_json=json.dumps(verify_info or {}, ensure_ascii=False),
                risk_score=risk_score,
                risk_reasons_json=json.dumps(risk_reasons or [], ensure_ascii=False),
                status=status,
                decided_by=decided_by,
                decide_reason=decide_reason,
                created_at=now,
                decided_at=now if status != "pending" else None,
            )
            sess.add(row)
            await sess.commit()
            await sess.refresh(row)
            return row

    async def get_join_request(self, request_id: int) -> JoinRequestRow | None:
        async with self.db.session() as sess:
            return await sess.get(JoinRequestRow, request_id)

    async def get_latest_join_request_username(
        self, group_key: str, user_id: str
    ) -> str:
        async with self.db.session() as sess:
            stmt = (
                select(JoinRequestRow.username)
                .where(
                    JoinRequestRow.group_key == group_key,
                    JoinRequestRow.user_id == user_id,
                    JoinRequestRow.username != "",
                    JoinRequestRow.username != user_id,
                )
                .order_by(JoinRequestRow.id.desc())
                .limit(1)
            )
            username = (await sess.execute(stmt)).scalar_one_or_none()
            return str(username or "").strip()

    async def list_join_requests(
        self,
        group_key: str | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[JoinRequestRow], int]:
        async with self.db.session() as sess:
            stmt = select(JoinRequestRow)
            count_stmt = select(func.count(JoinRequestRow.id))
            if group_key:
                stmt = stmt.where(JoinRequestRow.group_key == group_key)
                count_stmt = count_stmt.where(JoinRequestRow.group_key == group_key)
            if status:
                stmt = stmt.where(JoinRequestRow.status == status)
                count_stmt = count_stmt.where(JoinRequestRow.status == status)
            total = int((await sess.execute(count_stmt)).scalar_one())
            stmt = (
                stmt.order_by(JoinRequestRow.id.desc())
                .offset((max(page, 1) - 1) * page_size)
                .limit(page_size)
            )
            rows = list((await sess.execute(stmt)).scalars().all())
            return rows, total

    async def update_join_request_status(
        self,
        request_id: int,
        status: str,
        decided_by: str,
        decide_reason: str | None = None,
    ) -> JoinRequestRow | None:
        async with self.db.session() as sess:
            row = await sess.get(JoinRequestRow, request_id)
            if row is None:
                return None
            row.status = status
            row.decided_by = decided_by
            row.decide_reason = decide_reason
            row.decided_at = _now_utc()
            await sess.commit()
            await sess.refresh(row)
            return row

    async def count_recent_rejections(
        self, group_key: str, user_id: str, within_minutes: int = 10
    ) -> int:
        since = _now_utc() - timedelta(minutes=within_minutes)
        async with self.db.session() as sess:
            stmt = select(func.count(JoinRequestRow.id)).where(
                JoinRequestRow.group_key == group_key,
                JoinRequestRow.user_id == user_id,
                JoinRequestRow.status == "rejected",
                JoinRequestRow.created_at >= since,
            )
            return int((await sess.execute(stmt)).scalar_one())

    # ---------- Pending Verifications ----------

    async def create_verification(
        self,
        *,
        group_key: str,
        adapter: str,
        bot_self_id: str,
        group_id: str,
        user_id: str,
        username: str,
        mode: str,
        question: str,
        expected_answer: str,
        button_token: str | None,
        max_attempts: int,
        expires_at: datetime,
    ) -> PendingVerificationRow:
        # Cancel any existing pending verification for same user in same group
        await self.cancel_user_verifications(group_key, user_id)
        async with self.db.session() as sess:
            row = PendingVerificationRow(
                group_key=group_key,
                adapter=adapter,
                bot_self_id=bot_self_id,
                group_id=group_id,
                user_id=user_id,
                username=username,
                mode=mode,
                question=question,
                expected_answer=expected_answer,
                button_token=button_token,
                attempts=0,
                max_attempts=max_attempts,
                status="pending",
                expires_at=expires_at,
            )
            sess.add(row)
            await sess.commit()
            await sess.refresh(row)
            return row

    async def get_active_verification(
        self, group_key: str, user_id: str
    ) -> PendingVerificationRow | None:
        async with self.db.session() as sess:
            stmt = (
                select(PendingVerificationRow)
                .where(
                    PendingVerificationRow.group_key == group_key,
                    PendingVerificationRow.user_id == user_id,
                    PendingVerificationRow.status == "pending",
                )
                .order_by(PendingVerificationRow.id.desc())
                .limit(1)
            )
            return (await sess.execute(stmt)).scalar_one_or_none()

    async def get_verification_by_token(
        self, token: str
    ) -> PendingVerificationRow | None:
        async with self.db.session() as sess:
            stmt = (
                select(PendingVerificationRow)
                .where(
                    PendingVerificationRow.button_token == token,
                    PendingVerificationRow.status == "pending",
                )
                .limit(1)
            )
            return (await sess.execute(stmt)).scalar_one_or_none()

    async def update_verification(
        self, verification_id: int, **fields: Any
    ) -> PendingVerificationRow | None:
        async with self.db.session() as sess:
            row = await sess.get(PendingVerificationRow, verification_id)
            if row is None:
                return None
            for k, v in fields.items():
                if hasattr(row, k):
                    setattr(row, k, v)
            await sess.commit()
            await sess.refresh(row)
            return row

    async def list_expired_verifications(
        self, now: datetime | None = None
    ) -> list[PendingVerificationRow]:
        ref = now or _now_utc()
        async with self.db.session() as sess:
            stmt = select(PendingVerificationRow).where(
                PendingVerificationRow.status == "pending",
                PendingVerificationRow.expires_at <= ref,
            )
            return list((await sess.execute(stmt)).scalars().all())

    async def cancel_user_verifications(self, group_key: str, user_id: str) -> int:
        async with self.db.session() as sess:
            res = await sess.execute(
                update(PendingVerificationRow)
                .where(
                    PendingVerificationRow.group_key == group_key,
                    PendingVerificationRow.user_id == user_id,
                    PendingVerificationRow.status == "pending",
                )
                .values(status="cancelled")
            )
            await sess.commit()
            return int(cast(CursorResult[Any], res).rowcount or 0)

    # ---------- Warnings ----------

    async def add_warning(
        self,
        *,
        group_key: str,
        user_id: str,
        reason: str,
        source: str,
        operator_id: str,
        expires_at: datetime,
    ) -> MemberWarningRow:
        async with self.db.session() as sess:
            row = MemberWarningRow(
                group_key=group_key,
                user_id=user_id,
                reason=reason,
                source=source,
                operator_id=operator_id,
                expires_at=expires_at,
                revoked=False,
            )
            sess.add(row)
            await sess.commit()
            await sess.refresh(row)
            return row

    async def count_active_warnings(
        self, group_key: str, user_id: str, now: datetime | None = None
    ) -> int:
        ref = now or _now_utc()
        async with self.db.session() as sess:
            stmt = select(func.count(MemberWarningRow.id)).where(
                MemberWarningRow.group_key == group_key,
                MemberWarningRow.user_id == user_id,
                MemberWarningRow.revoked.is_(False),
                MemberWarningRow.expires_at > ref,
            )
            return int((await sess.execute(stmt)).scalar_one())

    async def list_warnings(
        self,
        group_key: str | None = None,
        user_id: str | None = None,
        active_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[MemberWarningRow], int]:
        ref = _now_utc()
        async with self.db.session() as sess:
            stmt = select(MemberWarningRow)
            count_stmt = select(func.count(MemberWarningRow.id))
            if group_key:
                stmt = stmt.where(MemberWarningRow.group_key == group_key)
                count_stmt = count_stmt.where(MemberWarningRow.group_key == group_key)
            if user_id:
                stmt = stmt.where(MemberWarningRow.user_id == user_id)
                count_stmt = count_stmt.where(MemberWarningRow.user_id == user_id)
            if active_only:
                stmt = stmt.where(
                    MemberWarningRow.revoked.is_(False),
                    MemberWarningRow.expires_at > ref,
                )
                count_stmt = count_stmt.where(
                    MemberWarningRow.revoked.is_(False),
                    MemberWarningRow.expires_at > ref,
                )
            total = int((await sess.execute(count_stmt)).scalar_one())
            stmt = (
                stmt.order_by(MemberWarningRow.id.desc())
                .offset((max(page, 1) - 1) * page_size)
                .limit(page_size)
            )
            rows = list((await sess.execute(stmt)).scalars().all())
            return rows, total

    async def revoke_warning(self, warn_id: int) -> MemberWarningRow | None:
        async with self.db.session() as sess:
            row = await sess.get(MemberWarningRow, warn_id)
            if row is None:
                return None
            row.revoked = True
            await sess.commit()
            await sess.refresh(row)
            return row

    # ---------- Blacklist ----------

    async def is_blacklisted(self, group_key: str, user_id: str) -> bool:
        async with self.db.session() as sess:
            stmt = (
                select(BlacklistRow.id)
                .where(
                    BlacklistRow.group_key.in_([group_key, "*"]),
                    BlacklistRow.user_id == user_id,
                )
                .limit(1)
            )
            return (await sess.execute(stmt)).scalar_one_or_none() is not None

    async def add_blacklist(
        self,
        group_key: str,
        user_id: str,
        reason: str = "",
        operator_id: str = "system",
    ) -> BlacklistRow:
        async with self.db.session() as sess:
            stmt = select(BlacklistRow).where(
                BlacklistRow.group_key == group_key,
                BlacklistRow.user_id == user_id,
            )
            row = (await sess.execute(stmt)).scalar_one_or_none()
            if row is None:
                row = BlacklistRow(
                    group_key=group_key,
                    user_id=user_id,
                    reason=reason,
                    operator_id=operator_id,
                )
                sess.add(row)
            else:
                row.reason = reason or row.reason
                row.operator_id = operator_id
            await sess.commit()
            await sess.refresh(row)
            return row

    async def remove_blacklist(self, group_key: str, user_id: str) -> bool:
        async with self.db.session() as sess:
            res = await sess.execute(
                delete(BlacklistRow).where(
                    BlacklistRow.group_key == group_key,
                    BlacklistRow.user_id == user_id,
                )
            )
            await sess.commit()
            return int(cast(CursorResult[Any], res).rowcount or 0) > 0

    async def list_blacklist(self, group_key: str) -> list[BlacklistRow]:
        async with self.db.session() as sess:
            stmt = (
                select(BlacklistRow)
                .where(BlacklistRow.group_key == group_key)
                .order_by(BlacklistRow.id.desc())
            )
            return list((await sess.execute(stmt)).scalars().all())

    # ---------- Audit Logs & Stats ----------

    async def add_audit_log(
        self,
        *,
        group_key: str,
        adapter: str,
        module: str,
        action: str,
        user_id: str | None = None,
        operator_id: str | None = None,
        detail: dict[str, Any] | None = None,
        success: bool = True,
        error_message: str | None = None,
    ) -> AuditLogRow:
        async with self.db.session() as sess:
            row = AuditLogRow(
                group_key=group_key,
                adapter=adapter,
                module=module,
                action=action,
                user_id=user_id,
                operator_id=operator_id,
                detail_json=json.dumps(detail or {}, ensure_ascii=False),
                success=success,
                error_message=error_message,
            )
            sess.add(row)
            await sess.commit()
            await sess.refresh(row)
            return row

    async def list_audit_logs(
        self,
        group_key: str | None = None,
        module: str | None = None,
        action: str | None = None,
        user_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[AuditLogRow], int]:
        async with self.db.session() as sess:
            stmt = select(AuditLogRow)
            count_stmt = select(func.count(AuditLogRow.id))
            if group_key:
                stmt = stmt.where(AuditLogRow.group_key == group_key)
                count_stmt = count_stmt.where(AuditLogRow.group_key == group_key)
            if module:
                stmt = stmt.where(AuditLogRow.module == module)
                count_stmt = count_stmt.where(AuditLogRow.module == module)
            if action:
                stmt = stmt.where(AuditLogRow.action == action)
                count_stmt = count_stmt.where(AuditLogRow.action == action)
            if user_id:
                stmt = stmt.where(AuditLogRow.user_id == user_id)
                count_stmt = count_stmt.where(AuditLogRow.user_id == user_id)
            total = int((await sess.execute(count_stmt)).scalar_one())
            stmt = (
                stmt.order_by(AuditLogRow.id.desc())
                .offset((max(page, 1) - 1) * page_size)
                .limit(page_size)
            )
            rows = list((await sess.execute(stmt)).scalars().all())
            return rows, total

    async def get_group_stats_24h(self, group_key: str | None = None) -> dict[str, int]:
        since = _now_utc() - timedelta(hours=24)
        async with self.db.session() as sess:
            stmt = (
                select(AuditLogRow.module, func.count(AuditLogRow.id))
                .where(AuditLogRow.created_at >= since)
                .group_by(AuditLogRow.module)
            )
            if group_key:
                stmt = stmt.where(AuditLogRow.group_key == group_key)
            rows = (await sess.execute(stmt)).all()
            counts = {str(mod): int(cnt) for mod, cnt in rows}
            return {
                "join_audit": counts.get("join_audit", 0),
                "verification": counts.get("verification", 0),
                "banned_word": counts.get("banned_word", 0),
                "anti_spam": counts.get("anti_spam", 0),
                "auto_reply": counts.get("auto_reply", 0),
                "punishment": counts.get("punishment", 0),
                "total": sum(counts.values()),
            }

    async def get_overview_stats(self) -> dict[str, Any]:
        async with self.db.session() as sess:
            group_count = int(
                (
                    await sess.execute(select(func.count(GroupConfigRow.group_key)))
                ).scalar_one()
            )
            pending_joins = int(
                (
                    await sess.execute(
                        select(func.count(JoinRequestRow.id)).where(
                            JoinRequestRow.status == "pending"
                        )
                    )
                ).scalar_one()
            )
            pending_verifications = int(
                (
                    await sess.execute(
                        select(func.count(PendingVerificationRow.id)).where(
                            PendingVerificationRow.status == "pending"
                        )
                    )
                ).scalar_one()
            )
            banned_word_count = int(
                (
                    await sess.execute(
                        select(func.count(BannedWordRow.id)).where(
                            BannedWordRow.enabled.is_(True)
                        )
                    )
                ).scalar_one()
            )
            auto_reply_count = int(
                (
                    await sess.execute(
                        select(func.count(AutoReplyRow.id)).where(
                            AutoReplyRow.enabled.is_(True)
                        )
                    )
                ).scalar_one()
            )
        stats_24h = await self.get_group_stats_24h()
        return {
            "group_count": group_count,
            "pending_join_requests": pending_joins,
            "pending_verifications": pending_verifications,
            "active_banned_words": banned_word_count,
            "active_auto_replies": auto_reply_count,
            "events_24h": stats_24h,
        }

    async def purge_old_audit_logs(self, retention_days: int) -> int:
        cutoff = _now_utc() - timedelta(days=retention_days)
        async with self.db.session() as sess:
            res = await sess.execute(
                delete(AuditLogRow).where(AuditLogRow.created_at < cutoff)
            )
            await sess.commit()
            return int(cast(CursorResult[Any], res).rowcount or 0)

    # ---------- AI Providers ----------

    async def create_ai_provider(
        self,
        *,
        name: str,
        base_url: str = "https://api.openai.com/v1",
        api_key: str = "",
        model: str = "gpt-4o-mini",
        timeout_sec: int = 15,
        temperature: float = 0.1,
        max_tokens: int = 512,
        enabled: bool = True,
        is_default: bool = False,
    ) -> AIProviderRow:
        async with self.db.session() as sess:
            if is_default:
                await sess.execute(update(AIProviderRow).values(is_default=False))
            row = AIProviderRow(
                name=name,
                base_url=base_url,
                api_key=api_key,
                model=model,
                timeout_sec=timeout_sec,
                temperature=temperature,
                max_tokens=max_tokens,
                enabled=enabled,
                is_default=is_default,
            )
            sess.add(row)
            await sess.commit()
            await sess.refresh(row)
            return row

    async def list_ai_providers(self) -> list[AIProviderRow]:
        async with self.db.session() as sess:
            res = await sess.scalars(
                select(AIProviderRow).order_by(
                    AIProviderRow.is_default.desc(), AIProviderRow.id.asc()
                )
            )
            return list(res.all())

    async def get_ai_provider(self, provider_id: int) -> AIProviderRow | None:
        async with self.db.session() as sess:
            return await sess.get(AIProviderRow, provider_id)

    async def get_default_ai_provider(self) -> AIProviderRow | None:
        async with self.db.session() as sess:
            row = await sess.scalar(
                select(AIProviderRow)
                .where(AIProviderRow.enabled.is_(True))
                .where(AIProviderRow.is_default.is_(True))
                .limit(1)
            )
            if row is not None:
                return row
            return await sess.scalar(
                select(AIProviderRow)
                .where(AIProviderRow.enabled.is_(True))
                .order_by(AIProviderRow.id.asc())
                .limit(1)
            )

    async def update_ai_provider(
        self,
        provider_id: int,
        **fields: Any,
    ) -> AIProviderRow | None:
        async with self.db.session() as sess:
            row = await sess.get(AIProviderRow, provider_id)
            if row is None:
                return None
            if fields.get("is_default") is True:
                await sess.execute(
                    update(AIProviderRow)
                    .where(AIProviderRow.id != provider_id)
                    .values(is_default=False)
                )
            for key, value in fields.items():
                if value is not None and hasattr(row, key):
                    setattr(row, key, value)
            row.updated_at = _now_utc()
            await sess.commit()
            await sess.refresh(row)
            return row

    async def delete_ai_provider(self, provider_id: int) -> bool:
        async with self.db.session() as sess:
            row = await sess.get(AIProviderRow, provider_id)
            if row is None:
                return False
            await sess.delete(row)
            await sess.commit()
            return True
