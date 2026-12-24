from .base import (
    AdapterRegistry,
    ExecutionResult,
    AdapterCapabilities,
    GroupAdapterExecutor,
    NormalizedJoinRequest,
)
from .generic import GenericFallbackExecutor
from .onebot_v11 import OneBotV11Executor
from .qq_official import QQOfficialExecutor


def create_default_registry() -> AdapterRegistry:
    registry = AdapterRegistry()
    registry.register(OneBotV11Executor())
    registry.register(QQOfficialExecutor())
    registry.register(GenericFallbackExecutor())
    return registry


__all__ = [
    "AdapterCapabilities",
    "AdapterRegistry",
    "ExecutionResult",
    "GenericFallbackExecutor",
    "GroupAdapterExecutor",
    "NormalizedJoinRequest",
    "OneBotV11Executor",
    "QQOfficialExecutor",
    "create_default_registry",
]
