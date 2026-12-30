# 适配器接入与能力说明

插件通过 `AdapterRegistry` 按 `bot.adapter.get_name()` 精确分流调用，决策层不直接导入任何适配器包。

## 1. OneBot V11 (`OneBot V11`)

适用于 NapCatQQ、LLOneBot、Lagrange.OneBot 等 NTQQ / OneBot V11 后端。

- **入群审批**：监听 `GroupRequestEvent`，执行 `set_group_add_request`。
- **惩罚动作**：`set_group_ban`（禁言/解禁）、`set_group_kick`（踢人/`reject_add_request=True` 封禁）、`delete_msg`（撤回）。
- **群同步**：通过 `get_group_list` 一键导入机器人所在群至 Web 后台。
- **验证降级**：OneBot V11 无原生交互按钮，选择 `button` 模式时自动降级为 `math` 算术验证。

## 2. QQ 官方 Bot (`QQ`)

基于 `nonebot-adapter-qq >= 1.7.4`。

- **推荐开启 Intent**：
  - `c2c_group_at_messages`（群消息/@消息）
  - `group_members`（群成员增减及入群申请回调）
  - 按需开启群普通消息与按钮交互回调权限。
- **兼容增强说明**：
  - 由于 `nonebot-plugin-uninfo 0.10.1` 尚未覆盖 `GroupJoinRequestEvent`、`GroupMemberAddEvent`、`GroupMemberRemoveEvent`、`GroupMessageCreateEvent` 且不查询 QQ 群角色，插件在 `context/extractor.py` 中自动补充提取并带 TTL 缓存调用 `get_group_member` 判定群主/管理员权限。
  - 识别 `GroupJoinRequestEvent.auto_approved`，已被官方自动审批策略通过的申请仅记录状态与日志，避免重复调用审批接口。
- **被动回复说明**：QQ 官方 API 限制主动推送频次，执行层在有来源事件时自动携带 `msg_id` 或 `event_id` 发送；无回复上下文（如定时超时提示）且触发平台限制时，安全捕获异常并记录审计日志。
- **按钮验证**：支持发送带交互按钮的消息并通过 `InteractionCreateEvent` + `put_interaction` 完成核验；若机器人暂无按钮模板权限，自动平滑降级为纯文本口令验证。
- **按钮审批**：开启群内待审批提醒后，群主或管理员可点击「通过」或「拒绝」。OneBot V11 等无审批按钮的适配器，以及未获卡片发送权限或未开启 WebSocket 按钮回调的 QQ Bot，会改用文字审批命令；Web 审批不受影响。

## 3. 通用降级执行器 (`*`)

对于 Telegram、Discord、OneBot V12、Satori 等其他平台：

- 收发消息通过 `nonebot-plugin-alconna.uniseg` (`UniMessage` / `Target`) 完成；
- 撤回消息尝试 `uniseg.message_recall`；
- 审批、禁言、踢人、封禁等未专门适配的动作会标记 `supported=False, degraded=True`，并记录审计日志与提示，不中断机器人主流程。

## 4. 扩展自定义适配器执行器

继承 `adapters.base.GroupAdapterExecutor` 并注册至 `AdapterRegistry`：

```python
from nonebot_plugin_group_management.adapters.base import (
    AdapterCapabilities,
    GroupAdapterExecutor,
)
from nonebot_plugin_group_management.services import get_service


class MyPlatformExecutor(GroupAdapterExecutor):
    adapter_name = "MyPlatform"
    capabilities = AdapterCapabilities(adapter_name="MyPlatform", mute=True, kick=True)
    # 实现各抽象方法...


get_service().registry.register(MyPlatformExecutor())
```
