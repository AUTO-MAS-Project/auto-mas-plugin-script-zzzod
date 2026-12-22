"""在配置删除事务中接管 ZZZ-OD 实例槽与账号恢复历史。"""

import asyncio
import shutil
from contextlib import AsyncExitStack
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from uuid import UUID, uuid4

from auto_mas_core import (
    CollectionChangeEvent,
    ConfigCollection,
    ConfigEntry,
    config_manager,
)
from auto_mas_core.host.utils import get_logger
from auto_mas_core.host.utils import io as _utils_io
from auto_mas_core.services import wait_until_settled

from .config import ZzzOdConfig, ZzzOdUserConfig
from .config_context import ZzzOdContext
from .slots import forget_allocated_slot
from .tools.backup_archive import (
    backup_root,
    mas_backup_root,
    project_backup_root,
    recycle_mas_backups,
    recycle_slot,
)

logger = get_logger("绝区零一条龙删除配置")


@dataclass(frozen=True)
class _Slot:
    number: int
    name: str


@dataclass(frozen=True)
class _Removal:
    script_id: str
    user_id: UUID | None
    root: Path | None
    slots: tuple[_Slot, ...]
    staged_history: Path | None = None


class ZzzOdRemoval:
    def __init__(self, context: ZzzOdContext) -> None:
        self.context = context
        self._users: dict[int, ConfigCollection] = {}
        self._pending: dict[tuple[UUID, UUID], _Removal] = {}
        self._script_receiver = partial(self._script_changed)
        self._user_receiver = partial(self._removed)

    def bind(self) -> None:
        scripts = self.context.scripts
        scripts.register_remove_guard(self._guard_script)
        scripts.connect(self._script_receiver, phase="both")
        for script in scripts.values():
            if isinstance(script, ZzzOdConfig):
                self._bind_users(script.users)

    def unbind(self) -> None:
        scripts = self.context.scripts
        scripts.unregister_remove_guard(self._guard_script)
        scripts.disconnect(self._script_receiver, phase="both")
        for users in tuple(self._users.values()):
            self._unbind_users(users)

    def _bind_users(self, users: ConfigCollection) -> None:
        if id(users) in self._users:
            return
        users.register_remove_guard(self._guard_user)
        users.connect(self._user_receiver, kind="remove")
        self._users[id(users)] = users

    def _unbind_users(self, users: ConfigCollection) -> None:
        if self._users.pop(id(users), None) is not None:
            users.unregister_remove_guard(self._guard_user)
            users.disconnect(self._user_receiver, kind="remove")

    def _script_changed(
        self, sender: ConfigCollection, event: CollectionChangeEvent
    ) -> None:
        if event.kind == "remove":
            self._removed(sender, event)
            for users in self._users.values():
                parent = users.parent
                if parent is event.entry:
                    config_manager.on_commit(partial(self._unbind_users, users))
                    break
        elif event.kind in {"init_add", "add", "replace_type"} and isinstance(
            event.entry, ZzzOdConfig
        ):
            self._bind_new_users(event.entry.users)
        elif event.kind == "reload_type" and event.entry_type is ZzzOdConfig:
            for uid in event.reloaded_uids:
                script = sender.get(uid)
                if isinstance(script, ZzzOdConfig):
                    self._bind_new_users(script.users)
        if event.kind in {"reload_type", "replace_type"}:
            for users in self._users.values():
                if users.deleted:
                    config_manager.on_commit(partial(self._unbind_users, users))

    def _bind_new_users(self, users: ConfigCollection) -> None:
        # 新账号集合在本轮激活发布后才允许注册生命周期守卫。
        config_manager.on_commit(partial(self._bind_users, users))

    def _root(self, script: ZzzOdConfig) -> Path | None:
        try:
            root = self.context.root(script)
        except (ValueError, OSError):
            return None
        self.context.ensure_install_unlocked(root)
        return root

    async def _guard_script(
        self, collection: ConfigCollection, uid: UUID, entry: ConfigEntry
    ) -> None:
        if not isinstance(entry, ZzzOdConfig):
            return
        root = self._root(entry)
        slots: dict[int, _Slot] = {}
        for user in entry.users.values():
            number = self.context.account_slot(root, user)
            if number > 0:
                slots.setdefault(number, _Slot(number, str(user.info.name or "")))

        # 宿主会独立移走整个托管目录。先复制恢复历史，失败回退时只删除副本。
        history = backup_root(str(uid)) / "mas"
        staging = None
        if history.is_dir():
            if history.resolve() != history.absolute() or any(
                item.is_symlink() or item.is_junction() for item in history.rglob("*")
            ):
                raise ValueError("一条龙恢复历史目录指向其他位置，无法安全删除托管")
            pending = project_backup_root() / "pending-removals"
            if pending.resolve() != pending.absolute():
                raise ValueError("一条龙恢复历史暂存目录指向其他位置，无法安全删除托管")
            staging = pending / f"{uid}-{uuid4().hex}"
            config_manager.on_rollback(
                partial(asyncio.to_thread, _utils_io.force_rmtree, staging)
            )
            await wait_until_settled(
                asyncio.create_task(
                    asyncio.to_thread(shutil.copytree, history, staging)
                )
            )
        self._stage(
            collection.uid,
            uid,
            _Removal(str(uid), None, root, tuple(slots.values()), staging),
        )

    async def _guard_user(
        self, collection: ConfigCollection, uid: UUID, entry: ConfigEntry
    ) -> None:
        script = collection.parent
        if not isinstance(script, ZzzOdConfig) or not isinstance(
            entry, ZzzOdUserConfig
        ):
            return
        root = self._root(script)
        number = self.context.account_slot(root, entry)
        if number <= 0:
            return
        slot = _Slot(number, str(entry.info.name or ""))
        self._stage(collection.uid, uid, _Removal(str(script.uid), uid, root, (slot,)))

    def _stage(self, collection_id: UUID, uid: UUID, removal: _Removal) -> None:
        key = (collection_id, uid)
        self._pending[key] = removal
        config_manager.on_rollback(partial(self._pending.pop, key, None))

    def _removed(self, sender: ConfigCollection, event: CollectionChangeEvent) -> None:
        if event.uid is None:
            return
        removal = self._pending.pop((sender.uid, event.uid), None)
        if removal is not None:
            config_manager.on_commit(partial(self._recycle, removal))

    async def _recycle(self, removal: _Removal) -> None:
        # 删除配置落盘后才能移走槽。这个顺序不依赖宿主目录清理的回调。
        await self.context.flush()
        root = removal.root
        staged = removal.staged_history
        if root is None:
            if staged is not None:
                logger.warning(f"安装目录不可用，已保留删除托管的恢复历史：{staged}")
            return
        # 先公开保存独立副本，即使仍有其他脚本使用同号槽也保留原托管的恢复历史。
        if staged is not None:
            for pool in sorted(staged.iterdir()):
                if pool.is_dir() and pool.name.isdecimal():
                    await asyncio.to_thread(
                        recycle_mas_backups,
                        root,
                        int(pool.name),
                        pool,
                        reason="删除托管",
                    )
            if not any(staged.iterdir()):
                staged.rmdir()
            else:
                logger.warning(f"部分托管恢复历史未能归档，已保留在：{staged}")

        if not removal.slots:
            return
        async with AsyncExitStack() as locks:
            for script in self.context.install_entries(root):
                ticket = await script.try_lock_x()
                if ticket is None:
                    logger.warning("安装目录正在使用，保留已删除配置的槽目录")
                    return
                locks.push_async_callback(script.unlock, ticket)
            for slot in removal.slots:
                await self._recycle_slot(root, removal, slot)

    async def _recycle_slot(self, root: Path, removal: _Removal, slot: _Slot) -> None:
        try:
            occupant = self.context.slot_occupant(
                root, removal.script_id, removal.user_id, slot.number
            )
            if occupant is not None:
                logger.info(f"槽 {slot.number:02d} 仍由「{occupant}」使用，保留槽目录")
                return
            reason = (
                "删除账号 " if removal.user_id is not None else "删除托管 "
            ) + slot.name
            if await asyncio.to_thread(recycle_slot, root, slot.number, reason=reason):
                forget_allocated_slot(root, slot.number)
            if removal.user_id is not None:
                pool = mas_backup_root(removal.script_id, slot.number)
                await asyncio.to_thread(
                    recycle_mas_backups, root, slot.number, pool, reason=reason
                )
        except Exception as error:
            logger.opt(exception=True).warning(
                f"配置已删除，槽 {slot.number:02d} 清理失败：{error}"
            )
