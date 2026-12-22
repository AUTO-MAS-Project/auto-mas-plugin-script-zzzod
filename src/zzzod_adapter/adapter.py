"""将插件配置、执行器和专项路由注册到 MAS。"""

from dataclasses import fields
from typing import Literal

from auto_mas_core import Config, ScriptAdapterPlugin, ScriptEntry, ScriptTypeDecl
from auto_mas_core.adapters.script import ExecutionSessionCheckContext
from auto_mas_core.execution_session import is_worker
from auto_mas_core.host.utils import is_admin
from fastapi import APIRouter

from .api import panel_router, router
from .api_service import get_service
from .auto_proxy import account_work
from .config import ZzzOdConfig, ZzzOdUserConfig
from .expander import ZzzOdExpander
from .removal import ZzzOdRemoval
from .tools.restore_service import RESTORE_POOLS

_api = APIRouter()
_api.include_router(router, prefix="/api/plugin/zzzod_adapter", tags=["脚本管理"])
_api.include_router(panel_router, prefix="/api/plugin/zzzod_adapter")


def _execution_session_reason(
    _config: ScriptEntry, context: ExecutionSessionCheckContext
) -> Literal["unsupported_config"] | None:
    if context.session.kind != "main" and not _account_work:
        # 旧宿主仍可运行主桌面，不能退回仅查询占用号的分身路径。
        return "unsupported_config"
    if context.session.kind == "child_session" and not is_admin():
        return "unsupported_config"
    return None


def _new_user_defaults() -> dict:
    return {"info": {"mode": "native", "if_quick_config": False}}


_account_work = (
    {"execution_session_account_work": account_work}
    if any(
        field.name == "execution_session_account_work"
        for field in fields(ScriptTypeDecl)
    )
    else {}
)
_user_defaults = (
    {"new_user_defaults": _new_user_defaults}
    if any(field.name == "new_user_defaults" for field in fields(ScriptTypeDecl))
    else {}
)


class ZzzOdAdapter(ScriptAdapterPlugin):
    _removal: ZzzOdRemoval | None = None
    wants = ("obs.save_replay",)
    script_type_key = "ZzzOd"
    api_router = _api
    decl = ScriptTypeDecl(
        script_type=ZzzOdConfig,
        user_type=ZzzOdUserConfig,
        expander_class=ZzzOdExpander,
        activity_game="zenless",
        execution_session_check=_execution_session_reason,
        restore_pools=tuple(RESTORE_POOLS),
        **_user_defaults,
        **_account_work,
    )

    async def pre_enable(self) -> None:
        # 分身仅挂载本轮账号快照，删除守卫和配置持久化由主端负责。
        if is_worker():
            return
        self._removal = ZzzOdRemoval(get_service(Config).context)
        self._removal.bind()

    async def on_disable(self) -> None:
        # 宿主先移除配置类型，集合的守卫和提交回调仍可使用这一实例。
        if self._removal is not None:
            self._removal.unbind()
            self._removal = None

    async def on_fail_cleanup(self, during, lifecycle_context, exc) -> None:
        if Config.ScriptConfig.entry_types.get(ZzzOdConfig.__name__) is not ZzzOdConfig:
            await self.on_disable()
