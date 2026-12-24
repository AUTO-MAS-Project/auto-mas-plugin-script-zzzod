"""将插件配置、执行器和专项路由注册到 MAS。"""

from dataclasses import fields
from pathlib import Path
from typing import Literal
from uuid import UUID

from auto_mas_core import Config, ScriptAdapterPlugin, ScriptEntry, ScriptTypeDecl
from auto_mas_core.adapters.script import ExecutionSessionCheckContext
from auto_mas_core.execution_session import is_worker
from auto_mas_core.host.utils import is_admin
from fastapi import APIRouter

from .api import panel_router, router
from .api_service import get_service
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
    if context.session.kind == "local_user":
        return "unsupported_config"
    if context.session.kind == "child_session" and not is_admin():
        return "unsupported_config"
    return None


def _used_slots(script: ScriptEntry, user_ids: frozenset[str]) -> set[int]:
    from .slots import collect_used_slot_idxs

    root = script.info.root_path
    if root is None or not Path(root).is_dir():
        raise ValueError("请设置绝区零一条龙安装目录")
    return collect_used_slot_idxs(
        Path(root),
        scripts=Config.ScriptConfig,
        exclude_uids={UUID(uid) for uid in user_ids},
    )


def _new_user_defaults() -> dict:
    return {"info": {"mode": "native", "if_quick_config": False}}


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
        execution_session_used_slots=_used_slots,
        restore_pools=tuple(RESTORE_POOLS),
        **_user_defaults,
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
        if self._removal is None:
            return
        if Config.ScriptConfig.entry_types.get(ZzzOdConfig.__name__) is not ZzzOdConfig:
            await self.on_disable()
