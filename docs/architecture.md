# 架构设计说明

`nonebot-plugin-group-management` 采用严格的 5 层架构设计，核心目标是让审核规则、风控状态与惩罚策略**完全独立于底层聊天协议**。

## 分层目录结构

```text
src/nonebot_plugin_group_management/
├── __init__.py          # 插件元数据、依赖声明、启动/关闭生命周期
├── config.py            # gm_* 配置模型
├── services.py          # 统一业务协调层（供 handlers/commands/scheduler/web 复用）
├── scheduler.py         # APScheduler 超时验证轮询、定时撤回与日志清理
├── storage/             # 持久化层（SQLAlchemy 2.0 Async + SQLite WAL）
│   ├── schemas.py       # 领域 Pydantic 模型（前后端与引擎共享）
│   ├── models.py        # 8 张 ORM 表定义
│   ├── database.py      # AsyncEngine 与 WAL 配置
│   └── repository.py    # 全部 CRUD、分页与统计聚合
├── context/             # 统一上下文与权限层
│   ├── models.py        # RoleLevel 与 UnifiedContext
│   └── extractor.py     # 基于 uninfo.get_session() + QQ 官方群事件补充提取
├── adapters/            # 适配器执行层（按 adapter.get_name() 分流）
│   ├── base.py          # AdapterCapabilities、GroupAdapterExecutor、AdapterRegistry
│   ├── onebot_v11.py    # OneBot V11 原生执行器
│   ├── qq_official.py   # QQ 官方 Bot API 执行器
│   └── generic.py       # 基于 alconna uniseg 的通用降级执行器
├── engine/              # 统一决策层（100% 平台无关）
│   ├── join_audit.py    # 入群申请预审与风控打分
│   ├── verification.py  # 入群后验证状态机（math / qa / button）
│   ├── welcome.py       # 进群欢迎模板安全渲染
│   ├── banned_words.py  # 违禁词归一化与多模式匹配
│   ├── anti_spam.py     # 滑动窗口刷屏/复读/外链/新成员严格期
│   ├── auto_reply.py    # 自动回复优先级匹配与冷却
│   └── punishment.py    # 警告衰减与阶梯升级 -> ActionPlan
├── handlers/            # 事件监听管线
│   ├── join_request.py  # 入群申请归一化与预审
│   ├── member_change.py # 入群/退群与验证/欢迎衔接
│   ├── interaction.py   # QQ 官方按钮交互回调
│   └── message_pipeline.py # Priority 5 验证拦截 -> 10 风控 -> 20 自动回复
├── commands/            # Alconna 管理指令 (/gm)
│   └── gm_commands.py
└── web/                 # FastAPI 后端与 Vue 3 静态产物托管
    ├── auth.py          # 纯标准库 HMAC-SHA256 Token 鉴权
    ├── schemas.py       # REST DTO
    ├── router.py        # /api/v1/* 接口与 SPA 静态托管
    ├── mount.py         # ASGI Driver 检测与挂载
    └── static/          # frontend/ 编译输出的静态资源
```

## 消息事件管线优先级

为了避免验证答题被违禁词/自动回复误处理，或违禁消息仍触发自动回复，消息监听器采用严格优先级分层：

1. **Priority 4 (`block=True`)**：`/gm` Alconna 管理指令。
2. **Priority 5**：待验证新成员答案拦截（命中待验证状态后调用 `matcher.stop_propagation()` 阻断后续管线）。
3. **Priority 10**：风控拦截层，先过 `BannedWordEngine` 再过 `AntiSpamEngine`（跳过配置了豁免的管理员及 `/gm` 指令）；命中后执行 `ActionPlan` 并阻断自动回复。
4. **Priority 20**：`AutoReplyEngine` 关键词自动回复。

## 数据库表结构（SQLite）

| 表名 | 用途 |
| --- | --- |
| `group_configs` | 按 `group_key` (`adapter:group_id`) 存储各群 `GroupSettings` JSON |
| `banned_word_rules` | 违禁词规则（支持单群或 `*` 全局规则） |
| `auto_reply_rules` | 自动回复规则（支持多触发词、优先级、冷却、定时撤回） |
| `join_requests` | 入群申请预审与人工审批队列 |
| `pending_verifications` | 入群后验证会话（重启不丢状态，超时由调度器扫表清理） |
| `member_warnings` | 警告记录与过期衰减时间 |
| `group_blacklist` | 本地黑名单（与入群秒拒、封禁动作联动） |
| `audit_logs` | 结构化审计日志 |
