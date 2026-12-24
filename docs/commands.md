# 群管指令完整手册 (`/gm`)

所有 `/gm` 指令基于 `nonebot-plugin-alconna` 构建，默认兼容 `/` 与无前缀（取决于 NoneBot 的 `COMMAND_START`）。  
**权限要求**：仅群管理员、群主或 `SUPERUSERS` 可执行。

## 总览与后台

| 指令 | 说明 |
| --- | --- |
| `/gm status` | 查看本群各模块开关、当前适配器能力清单及近 24h 拦截统计 |
| `/gm web` | 查看 Web 管理后台挂载路径与登录指引（不在公屏明文输出密码） |

## 入群申请预审 (`audit`)

| 指令 | 说明 |
| --- | --- |
| `/gm audit on` / `off` | 开启 / 关闭入群申请预审 |
| `/gm audit mode <auto\|manual\|hybrid>` | 切换审核模式 |
| `/gm audit kw-add <accept\|reject> <关键词>` | 添加放行暗号或拒绝关键词 |
| `/gm audit kw-del <accept\|reject> <关键词>` | 删除放行暗号或拒绝关键词 |
| `/gm audit pending` | 查看本群待人工审批的申请列表 |
| `/gm audit approve <申请ID>` | 审批通过指定申请 |
| `/gm audit reject <申请ID> [理由] [-b\|--blacklist]` | 拒绝指定申请，可选 `-b` 同步拉黑 |

## 进群验证 (`verify`)

| 指令 | 说明 |
| --- | --- |
| `/gm verify on` / `off` | 开启 / 关闭入群后群内验证 |
| `/gm verify mode <math\|qa\|button>` | 切换验证方式（非按钮平台自动降级 `math`） |
| `/gm verify timeout <秒>` | 设置超时时长（15~3600） |
| `/gm verify punish <kick\|ban\|mute>` | 设置超时或失败惩罚动作 |
| `/gm verify qa-add <问题> <答案1\|答案2>` | 向验证题库添加自定义问答 |

## 进群欢迎 (`welcome`)

| 指令 | 说明 |
| --- | --- |
| `/gm welcome on` / `off` | 开启 / 关闭进群欢迎 |
| `/gm welcome set <模板文本>` | 设置欢迎语（支持 `{at}` `{user_name}` `{user_id}` `{group_name}` `{group_id}`） |
| `/gm welcome autodel <秒>` | 设置欢迎语自动撤回秒数（`0` 为不撤回） |
| `/gm welcome test` | 向本群预览发送一次当前欢迎语 |

## 自动回复 (`reply`)

| 指令 | 说明 |
| --- | --- |
| `/gm reply add <名称> <触发词1\|触发词2> <回复模板> [-m exact\|contains\|prefix\|regex] [-c 冷却秒]` | 添加自动回复规则 |
| `/gm reply del <规则ID>` | 删除指定规则 |
| `/gm reply toggle <规则ID>` | 启用 / 停用指定规则 |
| `/gm reply list` | 列出本群及全局自动回复规则 |

## 违禁词 (`banword`)

| 指令 | 说明 |
| --- | --- |
| `/gm banword add <词或正则> [-m contains\|exact\|regex\|fuzzy] [-a none\|delete\|warn\|mute\|kick\|ban]` | 添加违禁词 |
| `/gm banword del <规则ID>` | 删除违禁词 |
| `/gm banword list` | 列出违禁词规则 |
| `/gm banword action <动作>` | 修改本群违禁词默认惩罚动作 |
| `/gm banword clear` | 清空本群所有违禁词 |

## 反垃圾 (`antispam`)

| 指令 | 说明 |
| --- | --- |
| `/gm antispam on` / `off` | 开启 / 关闭反垃圾 |
| `/gm antispam flood <最大条数> <时间窗秒>` | 设置高频刷屏阈值 |
| `/gm antispam repeat <最大次数> <时间窗秒>` | 设置复读刷屏阈值 |
| `/gm antispam links <on\|off>` | 开启 / 关闭未授权外链拦截 |
| `/gm antispam action <warn\|mute\|kick\|ban>` | 设置反垃圾默认惩罚动作 |

## 惩罚与警告 (`punish`)

| 指令 | 说明 |
| --- | --- |
| `/gm punish warn <@用户或ID> [理由]` | 手动警告（触发阈值会自动升级惩罚） |
| `/gm punish warns <@用户或ID>` | 查看用户当前有效警告 |
| `/gm punish unwarn <警告ID>` | 撤销指定警告记录 |
| `/gm punish mute <@用户或ID> <分钟>` | 禁言指定分钟 |
| `/gm punish unmute <@用户或ID>` | 解除禁言 |
| `/gm punish kick <@用户或ID>` | 移出群聊 |
| `/gm punish ban <@用户或ID> [理由]` | 封禁并加入本群黑名单 |
| `/gm punish threshold <次数> <mute\|kick\|ban>` | 设置警告升级阈值与动作 |
