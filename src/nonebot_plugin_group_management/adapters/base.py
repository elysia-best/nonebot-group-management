from abc import ABC, abstractmethod
from typing import Any

from nonebot import logger
from pydantic import Field, BaseModel
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna.uniseg import UniMessage

from ..storage.schemas import ActionPlan, ActionType, PlannedAction


class AdapterCapabilities(BaseModel):
    """适配器能力声明，供决策层降级与 Web 后台展示"""

    adapter_name: str
    approve_join_request: bool = False
    list_join_requests: bool = False
    mute: bool = False
    kick: bool = False
    ban: bool = False
    delete_message: bool = False
    button_interaction: bool = False
    passive_reply_only: bool = False


class NormalizedJoinRequest(BaseModel):
    """跨适配器标准化的入群申请模型"""

    adapter_name: str
    bot_self_id: str
    group_id: str
    group_key: str
    user_id: str
    username: str = ""
    user_level: int | None = None
    user_bio: str = ""
    request_token: str = ""
    sub_type: str = "add"
    comment: str = ""
    qa_pairs: list[tuple[str, str]] = Field(default_factory=list)
    risk_tips: str | None = None
    is_bot: bool = False
    apply_source: str = "self_apply"
    auto_approved_strategy_id: str | None = None
    event_id: str | None = None


class ExecutionResult(BaseModel):
    """适配器动作执行结果"""

    action: str
    success: bool = True
    supported: bool = True
    degraded: bool = False
    message_id: str | None = None
    detail: str = ""


class GroupAdapterExecutor(ABC):
    """适配器执行层抽象基类"""

    adapter_name: str
    capabilities: AdapterCapabilities

    @abstractmethod
    async def handle_join_request(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        request_token: str,
        sub_type: str = "add",
        approve: bool = True,
        reason: str | None = None,
        add_blacklist: bool = False,
    ) -> ExecutionResult:
        raise NotImplementedError

    @abstractmethod
    async def mute_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        duration_sec: int,
    ) -> ExecutionResult:
        raise NotImplementedError

    @abstractmethod
    async def unmute_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
    ) -> ExecutionResult:
        raise NotImplementedError

    @abstractmethod
    async def kick_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        reject_future: bool = False,
    ) -> ExecutionResult:
        raise NotImplementedError

    @abstractmethod
    async def ban_member(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        reason: str | None = None,
    ) -> ExecutionResult:
        raise NotImplementedError

    @abstractmethod
    async def delete_message(
        self,
        bot: Bot,
        *,
        group_id: str,
        message_id: str,
        event: Event | None = None,
    ) -> ExecutionResult:
        raise NotImplementedError

    @abstractmethod
    async def send_group_message(
        self,
        bot: Bot,
        *,
        group_id: str,
        message: str | UniMessage,
        reply_event: Event | None = None,
        event_id: str | None = None,
        msg_id: str | None = None,
    ) -> ExecutionResult:
        raise NotImplementedError

    async def send_join_approval_notice(
        self,
        bot: Bot,
        *,
        group_id: str,
        request_id: int,
        text: str,
        reply_event: Event | None = None,
        event_id: str | None = None,
    ) -> ExecutionResult:
        return await self.send_group_message(
            bot,
            group_id=group_id,
            message=(
                f"{text}\n处理：发送 /gm audit approve {request_id} 通过，"
                f"或发送 /gm audit reject {request_id} 拒绝。"
            ),
            reply_event=reply_event,
            event_id=event_id,
        )

    async def send_verification_prompt(
        self,
        bot: Bot,
        *,
        group_id: str,
        user_id: str,
        prompt_text: str | UniMessage,
        button_token: str | None = None,
        reply_event: Event | None = None,
        event_id: str | None = None,
        msg_id: str | None = None,
    ) -> ExecutionResult:
        return await self.send_group_message(
            bot,
            group_id=group_id,
            message=prompt_text,
            reply_event=reply_event,
            event_id=event_id,
            msg_id=msg_id,
        )

    async def ack_interaction(
        self,
        bot: Bot,
        *,
        interaction_id: str,
        code: int = 0,
    ) -> ExecutionResult:
        return ExecutionResult(
            action="ack_interaction",
            success=True,
            supported=False,
            degraded=True,
            detail="adapter does not support interaction ack",
        )

    async def list_groups(self, bot: Bot) -> list[dict[str, Any]]:
        return []


class AdapterRegistry:
    """按 adapter.get_name() 精确分流并执行 ActionPlan"""

    def __init__(self) -> None:
        self._executors: dict[str, GroupAdapterExecutor] = {}

    def register(self, executor: GroupAdapterExecutor) -> None:
        self._executors[executor.adapter_name] = executor

    def get_executor(self, bot_or_name: Bot | str) -> GroupAdapterExecutor:
        name = (
            bot_or_name
            if isinstance(bot_or_name, str)
            else bot_or_name.adapter.get_name()
        )
        if name in self._executors:
            return self._executors[name]
        if "*" in self._executors:
            return self._executors["*"]
        raise KeyError(f"未注册适配器执行器: {name}")

    def describe_all_capabilities(self) -> list[dict[str, Any]]:
        return [
            executor.capabilities.model_dump() for executor in self._executors.values()
        ]

    async def execute_action(
        self,
        bot: Bot,
        group_id: str,
        action: PlannedAction,
        *,
        event: Event | None = None,
        event_id: str | None = None,
        msg_id: str | None = None,
    ) -> ExecutionResult:
        executor = self.get_executor(bot)
        try:
            if action.action_type == ActionType.DELETE_MESSAGE:
                if not action.message_id:
                    return ExecutionResult(
                        action=action.action_type.value,
                        success=False,
                        detail="missing message_id",
                    )
                return await executor.delete_message(
                    bot,
                    group_id=group_id,
                    message_id=action.message_id,
                    event=event,
                )

            if action.action_type == ActionType.SEND_MESSAGE:
                approval_request_id = action.metadata.get("approval_request_id")
                if isinstance(approval_request_id, int):
                    return await executor.send_join_approval_notice(
                        bot,
                        group_id=group_id,
                        request_id=approval_request_id,
                        text=action.text or "",
                        reply_event=event,
                        event_id=event_id,
                    )
                button_token = action.metadata.get("button_token")
                uni_msg: str | UniMessage = action.metadata.get(
                    "uni_message", action.text or ""
                )
                if button_token:
                    return await executor.send_verification_prompt(
                        bot,
                        group_id=group_id,
                        user_id=action.target_user_id or "",
                        prompt_text=uni_msg,
                        button_token=str(button_token),
                        reply_event=event,
                        event_id=event_id,
                        msg_id=msg_id,
                    )
                return await executor.send_group_message(
                    bot,
                    group_id=group_id,
                    message=uni_msg,
                    reply_event=event,
                    event_id=event_id,
                    msg_id=msg_id,
                )

            if action.action_type == ActionType.MUTE:
                return await executor.mute_member(
                    bot,
                    group_id=group_id,
                    user_id=action.target_user_id or "",
                    duration_sec=max(action.duration_sec, 0),
                )

            if action.action_type == ActionType.UNMUTE:
                return await executor.unmute_member(
                    bot,
                    group_id=group_id,
                    user_id=action.target_user_id or "",
                )

            if action.action_type == ActionType.KICK:
                return await executor.kick_member(
                    bot,
                    group_id=group_id,
                    user_id=action.target_user_id or "",
                    reject_future=action.reject_future,
                )

            if action.action_type == ActionType.BAN:
                return await executor.ban_member(
                    bot,
                    group_id=group_id,
                    user_id=action.target_user_id or "",
                    reason=action.reason,
                )

            if action.action_type == ActionType.APPROVE_JOIN:
                return await executor.handle_join_request(
                    bot,
                    group_id=group_id,
                    user_id=action.target_user_id or "",
                    request_token=action.request_token or "",
                    sub_type=action.sub_type or "add",
                    approve=True,
                    reason=action.reason,
                    add_blacklist=False,
                )

            if action.action_type == ActionType.REJECT_JOIN:
                return await executor.handle_join_request(
                    bot,
                    group_id=group_id,
                    user_id=action.target_user_id or "",
                    request_token=action.request_token or "",
                    sub_type=action.sub_type or "add",
                    approve=False,
                    reason=action.reason,
                    add_blacklist=action.reject_future,
                )

            return ExecutionResult(
                action=action.action_type.value,
                success=False,
                supported=False,
                detail=f"unknown action: {action.action_type}",
            )
        except Exception as exc:
            logger.warning(
                f"适配器动作执行异常 [{executor.adapter_name}] "
                f"{action.action_type.value} group={group_id}: {exc}"
            )
            return ExecutionResult(
                action=action.action_type.value,
                success=False,
                supported=True,
                detail=str(exc),
            )

    async def execute_plan(
        self,
        bot: Bot,
        group_id: str,
        plan: ActionPlan,
        *,
        event: Event | None = None,
        event_id: str | None = None,
        msg_id: str | None = None,
    ) -> list[ExecutionResult]:
        results: list[ExecutionResult] = []
        for action in plan.actions:
            res = await self.execute_action(
                bot,
                group_id,
                action,
                event=event,
                event_id=event_id,
                msg_id=msg_id,
            )
            results.append(res)
        return results
