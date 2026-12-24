<div align="center">

# ✨ nonebot-plugin-group-management ✨

**基于 NoneBot2 的分层式通用群管理机器人插件**

[![python](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org)
[![nonebot](https://img.shields.io/badge/nonebot-2.5+-red.svg)](https://nonebot.dev)
[![adapters](https://img.shields.io/badge/adapters-OneBot%20V11%20%7C%20QQ%20Official%20%7C%20Generic-6366f1.svg)](#适配器能力矩阵)
[![license](https://img.shields.io/badge/code%20style-ruff-black.svg)](https://github.com/astral-sh/ruff)

</div>

## 特性亮点

- **分层解耦架构**：采用 `uninfo` 统一上下文 + `alconna` 跨平台指令与消息 + **统一决策层（100% 平台无关）** + **适配器执行层（按 `adapter.get_name()` 分流）**，避免将多协议兼容逻辑硬塞进单一文件。
- **双阶段进群验证**（参考 [TGBot 中文文档](https://tgbot.bot/cn/docs/)）：
  - **入群申请预审**：本地黑名单秒拒、关键词/暗号、问答核验、风控评分（含 QQ 官方 `risk_tips` / `bot` 标记 / `auto_approved`）、自动通过/拒绝及人工/Web 审批队列兜底。
  - **入群后群内验证**：支持算术题（`math`）、群自定义问答（`qa`）、交互按钮（`button`，不支持按钮的平台自动降级为算术题），超时自动踢出/封禁/禁言，重启后通过 SQLite + APScheduler 自动恢复扫表。
- **进群欢迎**：安全白名单变量（`{at}` / `{user_name}` / `{user_id}` / `{group_name}` / `{group_id}`）、可选配图、验证通过后再发送以及定时自动撤回。
- **自动回复**：支持精确、包含、前缀、正则匹配、优先级排序、规则冷却、正则捕获组变量插值与可选撤回。
- **违禁词过滤**：NFKC 全半角归一化、零宽字符清理、小写折叠与模糊分隔符剔除，支持 `contains` / `exact` / `regex` / `fuzzy`，管理员可配置豁免与单条惩罚覆盖。
- **反垃圾（Anti-Spam）**：基于滑动窗口的高频刷屏、重复/高相似复读、超长文本、艾特轰炸、外链拦截（带白名单）与新成员严格观察期。
- **阶梯惩罚引擎**：警告带有效期自动衰减与多级阈值升级（例如“警告 3 次自动禁言 60 分钟”），封禁自动同步本地黑名单并完整写入审计日志。
- **内置 Web 管理后台**：挂载在 FastAPI Driver 下的 Vue 3 + Vite + TypeScript 单页后台，支持总览看板、适配器能力矩阵、多群规则配置、违禁词批量导入、待审批入群申请一键处理、警告撤销、黑名单管理与审计日志分页检索。

## 架构总览

```mermaid
flowchart TB
    CMD["Alconna 指令 (/gm)"] --> CTX["统一上下文与权限层 (context/)"]
    EVT["事件管线 (handlers/)"] --> CTX
    WEB["FastAPI + Vue 3 后台 (web/)"] --> ENG["统一决策层 (engine/)"]
    SCHED["APScheduler 定时任务"] --> ENG
    CTX --> ENG
    ENG --> DB["SQLite 持久化层 (storage/)"]
    ENG --> REG["适配器执行层 (adapters/)"]
    REG -->|"OneBot V11"| OB11["OneBotV11Executor"]
    REG -->|"QQ"| QQ["QQOfficialExecutor"]
    REG -->|"*"| GEN["GenericFallbackExecutor"]
```

## 适配器能力矩阵

| 能力 | OneBot V11 | QQ 官方 Bot | Generic 降级 |
| --- | :---: | :---: | :---: |
| 入群审批 (`approve_join_request`) | ✅ | ✅ | 降级提醒 |
| 拉取入群申请列表 (`list_join_requests`) | - | ✅ | - |
| 禁言 / 解禁 (`mute`) | ✅ | ✅ | 降级提醒 |
| 踢人 (`kick`) | ✅ | ✅ | 降级提醒 |
| 封禁拉黑 (`ban`) | ✅ | ✅ | 本地黑名单 |
| 消息撤回 (`delete_message`) | ✅ | ✅ | `uniseg` 尽力尝试 |
| 按钮交互验证 (`button_interaction`) | 自动降级为算术题 | ✅（模板受限时降级文本） | 自动降级为算术题 |
| 被动回复限制 (`passive_reply_only`) | 否 | 是（自动携带 `msg_id`/`event_id`） | 否 |

## 快速开始

### 1. 安装依赖

```bash
uv sync --all-groups
```

### 2. 配置 `.env`

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `GM_DB_URL` | `None` | SQLAlchemy 异步数据库 URL；留空默认使用 `localstore` 下的 `group_management.db` |
| `GM_WEB_ENABLE` | `true` | 是否启用内置 Web 管理后台（需 FastAPI Driver） |
| `GM_WEB_PATH` | `/gm-admin` | Web 管理后台挂载路径前缀 |
| `GM_WEB_ADMIN_USERNAME` | `admin` | 后台登录用户名 |
| `GM_WEB_ADMIN_PASSWORD` | `""` | 后台登录密码；留空首次启动自动生成并写入 `data/web_credentials.json` 且打印在启动日志 |
| `GM_WEB_SECRET_KEY` | `""` | HMAC-SHA256 签名密钥；留空自动生成并持久化 |
| `GM_WEB_TOKEN_EXPIRE_HOURS` | `24` | 登录 Token 有效期（小时） |
| `GM_WEB_CORS_ORIGINS` | `[]` | 开发环境允许的跨域来源列表 |
| `GM_AUDIT_LOG_RETENTION_DAYS` | `30` | 审计日志保留天数 |
| `GM_QQ_ROLE_CACHE_TTL_SEC` | `300` | QQ 官方群成员角色缓存时间（秒） |
| `GM_VERIFY_SWEEP_INTERVAL_SEC` | `10` | 入群后验证超时轮询间隔（秒） |

### 3. 启动后访问

- 群管指令：在群内发送 `/gm status`（仅群管理员、群主或 `SUPERUSERS` 可用）。
- Web 管理后台：浏览器打开 `http://127.0.0.1:8080/gm-admin`（端口以 NoneBot 配置为准），使用启动日志中的初始凭据登录。

## 文档索引

- [架构设计说明](docs/architecture.md)
- [群管指令完整手册 (`/gm`)](docs/commands.md)
- [适配器接入与能力说明](docs/adapters.md)
- [Web 管理后台与 REST API 指南](docs/web-admin.md)

## 开发与验证

```bash
# 代码检查
uv run ruff check src tests

# 运行自动化测试
uv run pytest

# 构建前端管理后台（输出到 src/nonebot_plugin_group_management/web/static）
pnpm --dir frontend install
pnpm --dir frontend run build
```
