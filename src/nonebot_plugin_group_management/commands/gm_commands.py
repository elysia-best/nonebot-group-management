from arclet.alconna import Args, Option, Alconna, Arparma, Subcommand
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna import on_alconna
from nonebot_plugin_alconna.uniseg import At, UniMessage

from ..config import get_config
from ..context import (
    UnifiedContext,
    extract_context,
    resolve_qq_member_info,
)
from ..services import get_service
from ..storage.schemas import (
    QARule,
    MatchMode,
    ActionPlan,
    ActionType,
    VerifyMode,
    PunishAction,
    JoinAuditMode,
    PlannedAction,
    ReplyMatchMode,
)

gm_alconna = Alconna(
    "gm",
    Subcommand("status"),
    Subcommand("web"),
    Subcommand(
        "audit",
        Subcommand("on"),
        Subcommand("off"),
        Subcommand("mode", Args["mode", str]),
        Subcommand("kw-add", Args["kind", str]["keyword", str]),
        Subcommand("kw-del", Args["kind", str]["keyword", str]),
        Subcommand("pending"),
        Subcommand("approve", Args["request_id", int]),
        Subcommand(
            "reject",
            Args["request_id", int]["reason?", str],
            Option("--blacklist|-b"),
        ),
    ),
    Subcommand(
        "verify",
        Subcommand("on"),
        Subcommand("off"),
        Subcommand("mode", Args["mode", str]),
        Subcommand("timeout", Args["seconds", int]),
        Subcommand("punish", Args["action", str]),
        Subcommand("qa-add", Args["question", str]["answer", str]),
    ),
    Subcommand(
        "welcome",
        Subcommand("on"),
        Subcommand("off"),
        Subcommand("set", Args["text", str]),
        Subcommand("autodel", Args["seconds", int]),
        Subcommand("test"),
    ),
    Subcommand(
        "reply",
        Subcommand(
            "add",
            Args["name", str]["trigger", str]["reply", str],
            Option("-m|--mode", Args["mode", str]),
            Option("-c|--cooldown", Args["cooldown", int]),
        ),
        Subcommand("del", Args["rule_id", int]),
        Subcommand("list"),
        Subcommand("toggle", Args["rule_id", int]),
    ),
    Subcommand(
        "banword",
        Subcommand(
            "add",
            Args["word", str],
            Option("-m|--mode", Args["mode", str]),
            Option("-a|--action", Args["action", str]),
        ),
        Subcommand("del", Args["rule_id", int]),
        Subcommand("list"),
        Subcommand("action", Args["action", str]),
        Subcommand("clear"),
    ),
    Subcommand(
        "antispam",
        Subcommand("on"),
        Subcommand("off"),
        Subcommand("flood", Args["max_count", int]["window_sec", int]),
        Subcommand("repeat", Args["max_count", int]["window_sec", int]),
        Subcommand("links", Args["state", str]),
        Subcommand("action", Args["action", str]),
    ),
    Subcommand(
        "punish",
        Subcommand("warn", Args["target", At | str]["reason?", str]),
        Subcommand("warns", Args["target", At | str]),
        Subcommand("unwarn", Args["warn_id", int]),
        Subcommand("mute", Args["target", At | str]["minutes", int]),
        Subcommand("unmute", Args["target", At | str]),
        Subcommand("kick", Args["target", At | str]),
        Subcommand("ban", Args["target", At | str]["reason?", str]),
        Subcommand("threshold", Args["count", int]["action", str]),
    ),
)

gm_cmd = on_alconna(
    gm_alconna,
    use_cmd_start=True,
    priority=4,
    block=True,
)


def _target_user_id(target: At | str) -> str:
    if isinstance(target, At):
        return str(target.target)
    return str(target).strip().lstrip("@")


async def _resolve_target_name(bot: Bot, ctx: UnifiedContext, uid: str) -> str:
    if ctx.adapter_name == "QQ":
        meta = await resolve_qq_member_info(bot, ctx.group_id, uid)
        if meta.username:
            return meta.username
    return uid


async def _require_admin_ctx(bot: Bot, event: Event) -> UnifiedContext | None:
    ctx = await extract_context(bot, event)
    if ctx is None:
        await gm_cmd.finish("该指令仅支持在群聊中使用。")
    if not ctx.is_admin:
        await gm_cmd.finish("权限不足：仅群管理员、群主或超级用户可执行群管指令。")
    return ctx


async def _send_reply(text: str) -> None:
    await UniMessage.text(text).send()


@gm_cmd.handle()
async def handle_gm(bot: Bot, event: Event, result: Arparma) -> None:
    ctx = await _require_admin_ctx(bot, event)
    assert ctx is not None
    service = get_service()
    repo = service.repo
    _, settings = await repo.get_or_create_group(
        group_key=ctx.group_key,
        adapter=ctx.adapter_name,
        group_id=ctx.group_id,
        group_name=ctx.group_name,
    )

    if result.find("status") or not result.subcommands:
        stats = await repo.get_group_stats_24h(ctx.group_key)
        caps = service.registry.get_executor(bot).capabilities
        cap_flags = [
            name
            for name, enabled in (
                ("审批", caps.approve_join_request),
                ("禁言", caps.mute),
                ("踢人", caps.kick),
                ("封禁", caps.ban),
                ("撤回", caps.delete_message),
                ("按钮", caps.button_interaction),
            )
            if enabled
        ]
        audit_state = "开" if settings.join_audit.enabled else "关"
        verify_state = "开" if settings.verification.enabled else "关"
        welcome_state = "开" if settings.welcome.enabled else "关"
        bw_state = "开" if settings.banned_words.enabled else "关"
        as_state = "开" if settings.anti_spam.enabled else "关"
        caps_text = ", ".join(cap_flags) or "仅消息降级"
        msg = (
            f"【群管状态】{ctx.group_name or ctx.group_id}\n"
            f"适配器：{ctx.adapter_name}（能力：{caps_text}）\n"
            f"入群预审：{audit_state} ({settings.join_audit.mode.value})\n"
            f"进群验证：{verify_state} ({settings.verification.mode.value}, "
            f"{settings.verification.timeout_sec}s)\n"
            f"进群欢迎：{welcome_state}\n"
            f"违禁词：{bw_state} (默认:{settings.banned_words.default_action.value})\n"
            f"反垃圾：{as_state} (刷屏:{settings.anti_spam.flood_max_messages}/"
            f"{settings.anti_spam.flood_window_sec}s)\n"
            f"近24h事件：{stats['total']}"
            f"（违禁词 {stats['banned_word']} / 反垃圾 {stats['anti_spam']}"
            f" / 自动回复 {stats['auto_reply']} / 预审 {stats['join_audit']}）"
        )
        await _send_reply(msg)
        return

    if result.find("web"):
        cfg = get_config()
        if not cfg.gm_web_enable:
            await _send_reply("Web 管理后台当前未启用（gm_web_enable=false）。")
            return
        await _send_reply(
            f"Web 管理后台挂载路径：{cfg.gm_web_path}\n"
            f"管理员用户名：{cfg.gm_web_admin_username}\n"
            "初始随机密码请查看机器人启动日志或本地 web_credentials.json"
            "（请勿在群聊中明文分享）。"
        )
        return

    # ---------- audit ----------
    if result.find("audit"):
        if result.find("audit.on"):
            settings.join_audit.enabled = True
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply("已开启入群申请预审。")
        elif result.find("audit.off"):
            settings.join_audit.enabled = False
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply("已关闭入群申请预审。")
        elif result.find("audit.mode"):
            raw = str(result.all_matched_args["mode"]).lower()
            if raw not in {m.value for m in JoinAuditMode}:
                await _send_reply("无效模式，可选：auto / manual / hybrid")
                return
            settings.join_audit.mode = JoinAuditMode(raw)
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(f"入群预审模式已更新为：{raw}")
        elif result.find("audit.kw-add"):
            kind = str(result.all_matched_args["kind"]).lower()
            kw = str(result.all_matched_args["keyword"]).strip()
            if kind in ("accept", "allow"):
                if kw not in settings.join_audit.accept_keywords:
                    settings.join_audit.accept_keywords.append(kw)
                await repo.update_group_settings(ctx.group_key, settings)
                await _send_reply(f"已添加放行暗号：{kw}")
            elif kind in ("reject", "deny"):
                if kw not in settings.join_audit.reject_keywords:
                    settings.join_audit.reject_keywords.append(kw)
                await repo.update_group_settings(ctx.group_key, settings)
                await _send_reply(f"已添加拒绝关键词：{kw}")
            else:
                await _send_reply("类型请使用 accept 或 reject。")
        elif result.find("audit.kw-del"):
            kind = str(result.all_matched_args["kind"]).lower()
            kw = str(result.all_matched_args["keyword"]).strip()
            target_list = (
                settings.join_audit.accept_keywords
                if kind in ("accept", "allow")
                else settings.join_audit.reject_keywords
            )
            if kw in target_list:
                target_list.remove(kw)
                await repo.update_group_settings(ctx.group_key, settings)
                await _send_reply(f"已删除关键词：{kw}")
            else:
                await _send_reply(f"未找到关键词：{kw}")
        elif result.find("audit.pending"):
            rows, total = await repo.list_join_requests(
                group_key=ctx.group_key, status="pending", page=1, page_size=10
            )
            if not rows:
                await _send_reply("当前没有待审批的入群申请。")
                return
            lines = [f"待审批申请（共 {total} 条，展示最新 {len(rows)} 条）："]
            for r in rows:
                lines.append(
                    f"#{r.id} {r.username}({r.user_id}) "
                    f"风险:{r.risk_score} 附言:{r.comment or '无'}"
                )
            await _send_reply("\n".join(lines))
        elif result.find("audit.approve"):
            req_id = int(result.all_matched_args["request_id"])
            ok, detail, _ = await service.decide_join_request_by_id(
                req_id,
                approve=True,
                operator_id=ctx.user_id,
                bot=bot,
                group_key=ctx.group_key,
            )
            await _send_reply(
                f"申请 #{req_id} 审批通过{'成功' if ok else f'失败：{detail}'}"
            )
        elif result.find("audit.reject"):
            req_id = int(result.all_matched_args["request_id"])
            reason = result.all_matched_args.get("reason")
            add_bl = bool(result.find("audit.reject.blacklist"))
            ok, detail, _ = await service.decide_join_request_by_id(
                req_id,
                approve=False,
                operator_id=ctx.user_id,
                reason=str(reason) if reason else None,
                add_blacklist=add_bl,
                bot=bot,
                group_key=ctx.group_key,
            )
            await _send_reply(
                f"申请 #{req_id} 拒绝{'成功' if ok else f'失败：{detail}'}"
            )
        return

    # ---------- verify ----------
    if result.find("verify"):
        if result.find("verify.on"):
            settings.verification.enabled = True
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply("已开启入群后验证。")
        elif result.find("verify.off"):
            settings.verification.enabled = False
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply("已关闭入群后验证。")
        elif result.find("verify.mode"):
            raw = str(result.all_matched_args["mode"]).lower()
            if raw not in {m.value for m in VerifyMode}:
                await _send_reply("无效验证模式，可选：math / qa / button")
                return
            settings.verification.mode = VerifyMode(raw)
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(f"入群后验证模式已更新为：{raw}")
        elif result.find("verify.timeout"):
            sec = max(15, min(3600, int(result.all_matched_args["seconds"])))
            settings.verification.timeout_sec = sec
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(f"验证超时时长已设为 {sec} 秒。")
        elif result.find("verify.punish"):
            raw = str(result.all_matched_args["action"]).lower()
            if raw not in ("kick", "ban", "mute"):
                await _send_reply("无效超时惩罚，可选：kick / ban / mute")
                return
            settings.verification.timeout_action = PunishAction(raw)
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(f"验证超时惩罚已设为：{raw}")
        elif result.find("verify.qa-add"):
            q = str(result.all_matched_args["question"]).strip()
            ans = str(result.all_matched_args["answer"]).strip()
            settings.verification.qa_pool.append(
                QARule(
                    question=q,
                    expected_answers=[a.strip() for a in ans.split("|") if a.strip()],
                )
            )
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(f"已添加验证题：{q}")
        return

    # ---------- welcome ----------
    if result.find("welcome"):
        if result.find("welcome.on"):
            settings.welcome.enabled = True
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply("已开启进群欢迎。")
        elif result.find("welcome.off"):
            settings.welcome.enabled = False
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply("已关闭进群欢迎。")
        elif result.find("welcome.set"):
            settings.welcome.template = str(result.all_matched_args["text"])
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply("进群欢迎语已更新。")
        elif result.find("welcome.autodel"):
            sec = max(0, int(result.all_matched_args["seconds"]))
            settings.welcome.auto_delete_sec = sec
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(
                f"欢迎语自动撤回已设为 {sec} 秒。"
                if sec > 0
                else "已关闭欢迎语自动撤回。"
            )
        elif result.find("welcome.test"):
            plan = service.welcome.build_welcome_plan(
                group_id=ctx.group_id,
                group_name=ctx.group_name,
                user_id=ctx.user_id,
                user_name=ctx.user_name,
                settings=settings.model_copy(
                    update={
                        "welcome": settings.welcome.model_copy(update={"enabled": True})
                    }
                ),
            )
            if plan is not None:
                await service.execute_and_log_plan(
                    bot,
                    group_key=ctx.group_key,
                    group_id=ctx.group_id,
                    plan=plan,
                    user_id=ctx.user_id,
                    operator_id=ctx.user_id,
                    event=event,
                    event_id=ctx.event_id,
                    msg_id=ctx.message_id,
                )
        return

    # ---------- reply ----------
    if result.find("reply"):
        if result.find("reply.add"):
            name = str(result.all_matched_args["name"])
            trigger = str(result.all_matched_args["trigger"])
            reply_text = str(result.all_matched_args["reply"])
            mode = str(result.all_matched_args.get("mode") or "contains").lower()
            if mode not in {m.value for m in ReplyMatchMode}:
                await _send_reply(
                    "无效匹配模式，可选：exact / contains / prefix / regex"
                )
                return
            cooldown = int(result.all_matched_args.get("cooldown") or 5)
            row = await repo.add_auto_reply(
                group_key=ctx.group_key,
                name=name,
                triggers=[t.strip() for t in trigger.split("|") if t.strip()],
                reply_template=reply_text,
                match_mode=mode,
                cooldown_sec=max(0, cooldown),
            )
            await _send_reply(f"已添加自动回复 #{row.id}「{row.name}」({mode})")
        elif result.find("reply.del"):
            rule_id = int(result.all_matched_args["rule_id"])
            ok = await repo.delete_auto_reply(rule_id, group_key=ctx.group_key)
            await _send_reply(f"删除自动回复 #{rule_id}：{'成功' if ok else '未找到'}")
        elif result.find("reply.toggle"):
            rule_id = int(result.all_matched_args["rule_id"])
            rows = await repo.list_auto_replies(ctx.group_key, include_global=False)
            target = next((r for r in rows if r.id == rule_id), None)
            if target is None:
                await _send_reply(f"未找到本群自动回复 #{rule_id}")
                return
            await repo.update_auto_reply(rule_id, enabled=not target.enabled)
            await _send_reply(
                f"自动回复 #{rule_id} 已{'启用' if not target.enabled else '停用'}"
            )
        elif result.find("reply.list"):
            rows = await repo.list_auto_replies(ctx.group_key, include_global=True)
            if not rows:
                await _send_reply("暂无自动回复规则。")
                return
            lines = [f"自动回复规则（共 {len(rows)} 条）："]
            for r in rows[:20]:
                state = "开" if r.enabled else "关"
                scope = "全局" if r.group_key == "*" else "本群"
                lines.append(f"#{r.id} [{scope}/{state}] {r.name} ({r.match_mode})")
            await _send_reply("\n".join(lines))
        return

    # ---------- banword ----------
    if result.find("banword"):
        if result.find("banword.add"):
            word = str(result.all_matched_args["word"])
            mode = str(result.all_matched_args.get("mode") or "contains").lower()
            if mode not in {m.value for m in MatchMode}:
                await _send_reply(
                    "无效匹配模式，可选：contains / exact / regex / fuzzy"
                )
                return
            action = result.all_matched_args.get("action")
            action_str = str(action).lower() if action else None
            if action_str and action_str not in {a.value for a in PunishAction}:
                await _send_reply("无效惩罚动作，可选：none/delete/warn/mute/kick/ban")
                return
            row = await repo.add_banned_word(
                group_key=ctx.group_key,
                pattern=word,
                match_mode=mode,
                action_override=action_str,
                created_by=ctx.user_id,
            )
            await _send_reply(f"已添加违禁词 #{row.id}：{word} ({mode})")
        elif result.find("banword.del"):
            rule_id = int(result.all_matched_args["rule_id"])
            ok = await repo.delete_banned_word(rule_id, group_key=ctx.group_key)
            await _send_reply(f"删除违禁词 #{rule_id}：{'成功' if ok else '未找到'}")
        elif result.find("banword.list"):
            rows = await repo.list_banned_words(ctx.group_key, include_global=True)
            if not rows:
                await _send_reply("暂无违禁词规则。")
                return
            lines = [f"违禁词规则（共 {len(rows)} 条）："]
            for r in rows[:25]:
                scope = "全局" if r.group_key == "*" else "本群"
                act = r.action_override or "默认"
                lines.append(f"#{r.id} [{scope}] {r.pattern} ({r.match_mode}, {act})")
            await _send_reply("\n".join(lines))
        elif result.find("banword.action"):
            raw = str(result.all_matched_args["action"]).lower()
            if raw not in {a.value for a in PunishAction}:
                await _send_reply("无效惩罚动作，可选：none/delete/warn/mute/kick/ban")
                return
            settings.banned_words.default_action = PunishAction(raw)
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(f"违禁词默认惩罚已设为：{raw}")
        elif result.find("banword.clear"):
            count = await repo.clear_banned_words(ctx.group_key)
            await _send_reply(f"已清空本群 {count} 条违禁词规则。")
        return

    # ---------- antispam ----------
    if result.find("antispam"):
        if result.find("antispam.on"):
            settings.anti_spam.enabled = True
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply("已开启反垃圾检测。")
        elif result.find("antispam.off"):
            settings.anti_spam.enabled = False
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply("已关闭反垃圾检测。")
        elif result.find("antispam.flood"):
            cnt = max(2, int(result.all_matched_args["max_count"]))
            win = max(2, int(result.all_matched_args["window_sec"]))
            settings.anti_spam.flood_max_messages = cnt
            settings.anti_spam.flood_window_sec = win
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(f"刷屏阈值已更新：{win} 秒内最多 {cnt} 条。")
        elif result.find("antispam.repeat"):
            cnt = max(2, int(result.all_matched_args["max_count"]))
            win = max(5, int(result.all_matched_args["window_sec"]))
            settings.anti_spam.repeat_max_count = cnt
            settings.anti_spam.repeat_window_sec = win
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(f"复读阈值已更新：{win} 秒内最多 {cnt} 次。")
        elif result.find("antispam.links"):
            state = str(result.all_matched_args["state"]).lower()
            settings.anti_spam.block_links = state in ("on", "true", "1", "enable")
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(
                f"外链拦截已{'开启' if settings.anti_spam.block_links else '关闭'}。"
            )
        elif result.find("antispam.action"):
            raw = str(result.all_matched_args["action"]).lower()
            if raw not in ("warn", "mute", "kick", "ban"):
                await _send_reply("无效惩罚动作，可选：warn / mute / kick / ban")
                return
            settings.anti_spam.action = PunishAction(raw)
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(f"反垃圾惩罚动作已设为：{raw}")
        return

    # ---------- punish ----------
    if result.find("punish"):
        if result.find("punish.warn"):
            uid = _target_user_id(result.all_matched_args["target"])
            target_name = await _resolve_target_name(bot, ctx, uid)
            reason = str(result.all_matched_args.get("reason") or "管理员手动警告")
            plan = await service.punishment.evaluate_punishment(
                group_key=ctx.group_key,
                user_id=uid,
                user_name=target_name,
                source="manual",
                reason=reason,
                action=PunishAction.WARN,
                settings=settings,
                operator_id=ctx.user_id,
            )
            await service.execute_and_log_plan(
                bot,
                group_key=ctx.group_key,
                group_id=ctx.group_id,
                plan=plan,
                user_id=uid,
                operator_id=ctx.user_id,
                event=event,
                event_id=ctx.event_id,
                msg_id=ctx.message_id,
            )
        elif result.find("punish.warns"):
            uid = _target_user_id(result.all_matched_args["target"])
            target_name = await _resolve_target_name(bot, ctx, uid)
            rows, total = await repo.list_warnings(
                group_key=ctx.group_key, user_id=uid, active_only=True, page_size=10
            )
            if not rows:
                await _send_reply(f"用户 {target_name} 当前无有效警告。")
                return
            lines = [f"用户 {target_name} 当前有效警告 {total} 次："]
            for w in rows:
                lines.append(f"#{w.id} [{w.source}] {w.reason}")
            await _send_reply("\n".join(lines))
        elif result.find("punish.unwarn"):
            wid = int(result.all_matched_args["warn_id"])
            row = await repo.revoke_warning(wid)
            await _send_reply(f"已撤销警告 #{wid}" if row else f"未找到警告记录 #{wid}")
        elif result.find("punish.mute"):
            uid = _target_user_id(result.all_matched_args["target"])
            target_name = await _resolve_target_name(bot, ctx, uid)
            minutes = max(1, int(result.all_matched_args["minutes"]))
            plan = await service.punishment.evaluate_punishment(
                group_key=ctx.group_key,
                user_id=uid,
                user_name=target_name,
                source="manual",
                reason="管理员禁言",
                action=PunishAction.MUTE,
                settings=settings,
                mute_duration_sec=minutes * 60,
                operator_id=ctx.user_id,
            )
            await service.execute_and_log_plan(
                bot,
                group_key=ctx.group_key,
                group_id=ctx.group_id,
                plan=plan,
                user_id=uid,
                operator_id=ctx.user_id,
                event=event,
                event_id=ctx.event_id,
                msg_id=ctx.message_id,
            )
        elif result.find("punish.unmute"):
            uid = _target_user_id(result.all_matched_args["target"])
            target_name = await _resolve_target_name(bot, ctx, uid)
            plan = ActionPlan(
                module="manual",
                reason="管理员解除禁言",
                actions=[
                    PlannedAction(action_type=ActionType.UNMUTE, target_user_id=uid),
                    PlannedAction(
                        action_type=ActionType.SEND_MESSAGE,
                        text=f"已解除 {target_name} 的禁言。",
                    ),
                ],
            )
            await service.execute_and_log_plan(
                bot,
                group_key=ctx.group_key,
                group_id=ctx.group_id,
                plan=plan,
                user_id=uid,
                operator_id=ctx.user_id,
                event=event,
                event_id=ctx.event_id,
                msg_id=ctx.message_id,
            )
        elif result.find("punish.kick"):
            uid = _target_user_id(result.all_matched_args["target"])
            target_name = await _resolve_target_name(bot, ctx, uid)
            plan = await service.punishment.evaluate_punishment(
                group_key=ctx.group_key,
                user_id=uid,
                user_name=target_name,
                source="manual",
                reason="管理员移出群聊",
                action=PunishAction.KICK,
                settings=settings,
                operator_id=ctx.user_id,
            )
            await service.execute_and_log_plan(
                bot,
                group_key=ctx.group_key,
                group_id=ctx.group_id,
                plan=plan,
                user_id=uid,
                operator_id=ctx.user_id,
                event=event,
                event_id=ctx.event_id,
                msg_id=ctx.message_id,
            )
        elif result.find("punish.ban"):
            uid = _target_user_id(result.all_matched_args["target"])
            target_name = await _resolve_target_name(bot, ctx, uid)
            reason = str(result.all_matched_args.get("reason") or "管理员封禁")
            plan = await service.punishment.evaluate_punishment(
                group_key=ctx.group_key,
                user_id=uid,
                user_name=target_name,
                source="manual",
                reason=reason,
                action=PunishAction.BAN,
                settings=settings,
                operator_id=ctx.user_id,
            )
            await service.execute_and_log_plan(
                bot,
                group_key=ctx.group_key,
                group_id=ctx.group_id,
                plan=plan,
                user_id=uid,
                operator_id=ctx.user_id,
                event=event,
                event_id=ctx.event_id,
                msg_id=ctx.message_id,
            )
        elif result.find("punish.threshold"):
            cnt = max(1, int(result.all_matched_args["count"]))
            raw = str(result.all_matched_args["action"]).lower()
            if raw not in ("mute", "kick", "ban"):
                await _send_reply("无效升级动作，可选：mute / kick / ban")
                return
            settings.punishment.warn_threshold = cnt
            settings.punishment.warn_escalation_action = PunishAction(raw)
            await repo.update_group_settings(ctx.group_key, settings)
            await _send_reply(f"警告阈值已设为 {cnt} 次后自动执行 {raw}。")
