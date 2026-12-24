from nonebot_plugin_alconna.uniseg import At, Text, Image, UniMessage

from ..storage.schemas import ActionPlan, ActionType, GroupSettings, PlannedAction


def render_welcome_message(
    template: str,
    *,
    user_id: str,
    user_name: str,
    group_id: str,
    group_name: str,
    image_url: str | None = None,
) -> UniMessage:
    """安全渲染进群欢迎 UniMessage（避免 str.format 注入）"""
    safe_group = group_name or group_id
    safe_user = user_name or user_id
    msg = UniMessage()

    parts = template.split("{at}")
    for idx, part in enumerate(parts):
        if part:
            rendered = (
                part.replace("{user_name}", safe_user)
                .replace("{user_id}", user_id)
                .replace("{group_name}", safe_group)
                .replace("{group_id}", group_id)
            )
            msg.append(Text(rendered))
        if idx < len(parts) - 1:
            msg.append(At("user", user_id))

    if image_url:
        msg.append(Image(url=image_url))
    return msg


class WelcomeEngine:
    """进群欢迎语编排引擎"""

    def build_welcome_plan(
        self,
        *,
        group_id: str,
        group_name: str,
        user_id: str,
        user_name: str,
        settings: GroupSettings,
    ) -> ActionPlan | None:
        cfg = settings.welcome
        if not cfg.enabled or not cfg.template.strip():
            return None
        uni_msg = render_welcome_message(
            cfg.template,
            user_id=user_id,
            user_name=user_name,
            group_id=group_id,
            group_name=group_name,
            image_url=cfg.image_url,
        )
        plain = uni_msg.extract_plain_text()
        return ActionPlan(
            module="welcome",
            reason="发送进群欢迎语",
            actions=[
                PlannedAction(
                    action_type=ActionType.SEND_MESSAGE,
                    target_user_id=user_id,
                    text=plain,
                    auto_delete_sec=cfg.auto_delete_sec,
                    metadata={"uni_message": uni_msg},
                )
            ],
        )
