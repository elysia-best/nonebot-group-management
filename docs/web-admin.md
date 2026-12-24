# Web 管理后台与 REST API 指南

插件内置基于 **FastAPI + Vue 3 + Vite + TypeScript** 的管理后台，与 NoneBot2 同进程挂载运行，无需额外启动后端服务。

## 启用与登录

1. 确保 NoneBot2 使用了 **FastAPI Driver**（如 `DRIVER=~fastapi+~websockets`）。
2. 默认访问路径：`http://<HOST>:<PORT>/gm-admin`。
3. 若 `.env` 中未指定 `GM_WEB_ADMIN_PASSWORD`，插件首次启动会自动生成高熵随机密码与签名密钥，持久化保存至 `localstore` 数据目录下的 `web_credentials.json`，并在启动日志中打印一次。
4. 登录认证采用纯标准库 **HMAC-SHA256** 签名的 Bearer Token，支持自定义有效期 `GM_WEB_TOKEN_EXPIRE_HOURS`。

> 若当前 NoneBot 使用非 FastAPI Driver，插件会自动跳过 Web 挂载并打印警告日志，不影响机器人群管核心功能。

## 主要 REST API（前缀 `/gm-admin/api/v1`）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/health` | 健康检查（无需鉴权） |
| `POST` | `/auth/login` | 登录换取 Bearer Token |
| `GET` | `/auth/me` | 获取当前登录管理员 |
| `GET` | `/overview` | 总览统计、在线 Bot 与适配器能力矩阵、近期审计日志 |
| `GET` | `/groups` | 已纳管群组列表 |
| `POST` | `/groups/sync` | 从在线 Bot 同步群列表 |
| `GET` | `/groups/{group_key}` | 获取单群详情、配置与 24h 统计 |
| `PUT` | `/groups/{group_key}/settings` | 保存单群 6 大模块配置 |
| `GET/POST` | `/groups/{group_key}/banned-words` | 查询/新增违禁词 |
| `POST` | `/groups/{group_key}/banned-words/batch` | 批量导入违禁词（自动去重） |
| `PUT/DELETE` | `/banned-words/{rule_id}` | 更新/删除违禁词 |
| `GET/POST` | `/groups/{group_key}/auto-replies` | 查询/新增自动回复规则 |
| `PUT/DELETE` | `/auto-replies/{rule_id}` | 更新/删除自动回复规则 |
| `GET` | `/join-requests` | 分页查询入群申请（支持按状态/群筛选） |
| `POST` | `/join-requests/{id}/approve` | 通过入群申请（实时联动在线 Bot） |
| `POST` | `/join-requests/{id}/reject` | 拒绝入群申请（支持同时拉黑） |
| `GET` | `/warnings` | 分页查询警告记录 |
| `POST` | `/warnings/{id}/revoke` | 撤销警告记录 |
| `GET/POST/DELETE` | `/groups/{group_key}/blacklist` | 管理群黑名单 |
| `GET` | `/audit-logs` | 多条件分页查询审计日志 |

Swagger 交互式接口文档位于 `/gm-admin/api/docs`。

## 前端开发与打包

前端源码位于仓库根目录 `frontend/`，使用 Hash 路由，因此挂载在任意自定义 `GM_WEB_PATH` 下都能正常运行。

```bash
# 安装依赖
pnpm --dir frontend install

# 本地开发（默认代理至 http://127.0.0.1:8080/gm-admin/api）
pnpm --dir frontend run dev

# 生产构建（产物输出到 src/nonebot_plugin_group_management/web/static/）
pnpm --dir frontend run build
```
