"""同一份托管配置经本地入口和分身 used_slots RPC 分配后回读。"""

import asyncio
import threading
from contextlib import AsyncExitStack, ExitStack, nullcontext
from contextvars import copy_context
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from app.config import ConfigCollection, config_manager
from app.core import Config, Plugin
from app.execution_session.errors import SessionUnavailable
from app.execution_session.remote_runner import RemoteL3Runner
from app.execution_session.rpc_bridge import Accounts
from app.models.task import TaskItem, TaskScriptItem, TaskUserItem
from app.services import script_install
from app.utils import io as config_io

from zzzod_adapter.adapter import ZzzOdAdapter
from zzzod_adapter.config import ZzzOdConfig, ZzzOdUserConfig
from zzzod_adapter.expander import ZzzOdExpander
from zzzod_adapter.slots import (
    _allocated_ledger_path,
    _record_allocated_slot,
    allocate_batch_slots,
    collect_slot_owners,
    prepare_occupied_slots,
    recycle_unbound_slots,
)
from zzzod_adapter.tools import instance_dir


class _SessionBridge:
    """将分身线程的同步读写和异步提交都交回同一个宿主循环。"""

    def __init__(self, runner):
        self.runner = runner
        self.loop = asyncio.get_running_loop()
        self.context = copy_context()
        self.statistics = set()

    async def _dispatch(self, method, data):
        return await asyncio.create_task(
            self.runner.dispatch(method, data), context=self.context
        )

    def _submit(self, method, data):
        return asyncio.run_coroutine_threadsafe(self._dispatch(method, data), self.loop)

    async def call(self, method, **data):
        return await asyncio.wrap_future(self._submit(method, data))

    def call_sync(self, method, data):
        return self._submit(method, data).result(timeout=5)

    def close_owner(self, epoch, owner):
        self.call_sync("cfg.close_owner", {"epoch": epoch, "owner": owner})


@pytest.mark.parametrize("remote", [False, True])
@pytest.mark.parametrize("busy", [False, True])
async def test_allocate_and_reload(tmp_path, monkeypatch, remote, busy):
    work = tmp_path / "mas"
    work.mkdir()
    monkeypatch.chdir(work)
    root = tmp_path / "od"
    (root / "src").mkdir(parents=True)
    for idx in (1002, 1003, 1004):
        directory = instance_dir(root, idx)
        directory.mkdir(parents=True)
        (directory / "game_account.yml").write_bytes(b"keep: true")
        _record_allocated_slot(root, idx, str(uuid4()))
    (root / "config" / "one_dragon.yml").write_bytes(b"instance_list: [{idx: 1003}]")
    path = work / "scripts.yaml"
    scripts = ConfigCollection.build([ZzzOdConfig], file=path)
    await scripts.activate()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    decl = ZzzOdAdapter.decl
    monkeypatch.setattr(
        Plugin, "execution_adapter", lambda _: nullcontext((decl, "test"))
    )
    payload = {
        "info": {"root_path": str(root)},
        "run": {"account_switch": "多实例切换"},
    }
    sid, other = [scripts.add(ZzzOdConfig, payload=payload) for _ in range(2)]
    await scripts.commit()
    script, peer = scripts[sid], scripts[other]
    assert script.info.root_path == root
    peer.users.add(ZzzOdUserConfig, payload={"info": {"slot_idx": 1004}})
    # 模拟同安装活账号尚未写回 slot_idx、仅在台账登记的在用槽 1007。
    live_uid = peer.users.add(ZzzOdUserConfig, payload={"info": {"slot_idx": -1}})
    await peer.users.commit()
    _record_allocated_slot(root, 1007, str(live_uid))
    instance_dir(root, 1007).mkdir(parents=True)
    ids = [
        script.users.add(
            ZzzOdUserConfig, payload={"info": {"slot_idx": idx, "mode": "shared"}}
        )
        for idx in (-1, 1001, -1)
    ]
    await script.users.commit()
    # 无目录、无持久绑定的同批账号仍能从台账认领，前面的新号不得抢占。
    _record_allocated_slot(root, 1005, str(ids[2]))
    task = TaskItem()
    await task.activate()
    rid = task.scripts.add(TaskScriptItem, payload={"info": {"script_id": str(sid)}})
    await task.scripts.commit()
    run = task.scripts[rid]
    for uid in ids:
        run.users.add(TaskUserItem, payload={"info": {"user_id": str(uid)}})
    await run.users.commit()
    users = tuple(run.users.values())
    # 先保存初始绑定，回读时只检查本轮批次实际提交的变化。
    await config_manager.flush()
    result = {}

    class SlotExpander(ZzzOdExpander):
        async def _run_bound_group(self, participants):
            # 只替换游戏启动，准入、组租约和槽号提交都走实际入口。
            entries = tuple(entry for _, entry in participants)
            assert all(entry.is_locked for entry in entries)
            if self.used_slots is not None:
                with pytest.raises(SessionUnavailable):
                    await self.used_slots([str(uuid4())])
                used_idxs = await self.used_slots([str(uid) for uid in ids])
            else:
                used_idxs = prepare_occupied_slots(
                    root, scripts=scripts, script_id=str(sid), exclude_uids=set(ids)
                )
            assert {1004, 1007} <= used_idxs
            result.update(
                await allocate_batch_slots(root, entries, used_idxs, script_id=str(sid))
            )

    async def dispatch(bridge=None):
        expander = SlotExpander(run, script)
        if bridge is not None:
            accounts = Accounts(bridge, ZzzOdUserConfig)
            expander.account_scope = accounts.open
            expander.account_group_scope = accounts.group
            expander.used_slots = accounts.used_slots
        async with asyncio.timeout(10):
            await expander.dispatch_users(users)

    async with AsyncExitStack() as stack:
        stack.push_async_callback(script.unlock, await script.lock_x(cascade=False))
        if busy:
            stack.push_async_callback(peer.unlock, await peer.lock_x())
        stack.enter_context(script_install.installation_access(root))
        if remote:
            bridge = _SessionBridge(RemoteL3Runner(run, script))
            await asyncio.to_thread(asyncio.run, dispatch(bridge))
        else:
            await dispatch()
        assert all(not script.users[uid].is_locked for uid in ids)
        with pytest.raises(script_install.InstallUnsafeError):
            with script_install.installation_access(root):
                pytest.fail("安装锁提前释放")
    expected = [1006, 1001, 1005] if busy or remote else [1002, 1001, 1005]
    assert result == dict(zip(map(str, ids), expected, strict=True))
    with script_install.installation_access(root):
        assert instance_dir(root, 1002).exists() is (busy or remote)
        for idx in (1003, 1004):
            assert (
                instance_dir(root, idx) / "game_account.yml"
            ).read_bytes() == b"keep: true"
        owners = collect_slot_owners(root, scripts=scripts)
        assert owners[1007][0]["userId"] == str(live_uid)
        recycle_unbound_slots(
            root, scripts=scripts, only_allocated=False, swallow=False
        )
        assert instance_dir(root, 1007).is_dir()
    await config_manager.flush()
    persisted = config_io.read_dict_file(path)["data"][str(sid)]
    reloaded = ZzzOdConfig.build(payload=persisted)
    await reloaded.activate()
    from zzzod_adapter.config_context import ZzzOdContext

    context = ZzzOdContext(scripts, flush=config_manager.flush, add_user=AsyncMock())
    assert [context.account_slot(root, reloaded.users[uid]) for uid in ids] == expected
    assert [reloaded.users[uid].info.slot_idx for uid in ids] == expected


@pytest.mark.parametrize("gui", [False, True])
@pytest.mark.parametrize("stage", ["archive", "recycle"])
async def test_cancel_during_injection_keeps_install_lock(
    tmp_path, monkeypatch, stage, gui
):
    """归档或无主槽回收进行中取消时，线程退出前不得释放安装锁。"""
    from zzzod_adapter.auto_proxy import ZzzOdAutoProxyWorker
    from zzzod_adapter.gui_session import ZzzOdConfigWorker

    root = tmp_path / "od"
    root.mkdir()
    started = threading.Event()
    release = threading.Event()

    def pause(_root, *_args, **_kwargs):
        started.set()
        assert release.wait(timeout=5), "测试线程未被放行"
        return set()

    module = "zzzod_adapter.gui_session" if gui else "zzzod_adapter.auto_proxy"
    monkeypatch.setattr(f"{module}.restore_instance_view", lambda _: None)
    monkeypatch.setattr(
        f"{module}.archive_onedragon_backup",
        pause if stage == "archive" else lambda _: None,
    )
    monkeypatch.setattr(f"{module}.prepare_occupied_slots", pause)

    if gui:
        worker = ZzzOdConfigWorker.__new__(ZzzOdConfigWorker)
        worker.root_path = root
        worker.cur_user_config = SimpleNamespace(uid=uuid4())
        worker.view_only = False
        worker._launched = worker._changed_native_active = False
        worker.process_manager = SimpleNamespace(kill=AsyncMock())
    else:
        worker = ZzzOdAutoProxyWorker.__new__(ZzzOdAutoProxyWorker)
        worker.script_root_path = root
        worker._used_slots = None
        worker._run_started = False
        worker.run_user_scripts_after = lambda: asyncio.sleep(0)
    worker.script_info = SimpleNamespace(script_id=str(uuid4()))
    worker._installation = ExitStack()

    async def run_and_finish():
        if gui:
            await worker.prepare()
        else:
            worker._installation.enter_context(script_install.installation_access(root))
        try:
            if gui:
                await worker.main_logic()
            else:
                await worker._prepare_injection([])
        finally:
            await worker.finish()

    task = asyncio.create_task(run_and_finish())
    try:
        assert await asyncio.to_thread(started.wait, 5), "后台线程未进入目标阶段"
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done(), "后台线程仍在运行时任务提前退出"
        with pytest.raises(script_install.InstallUnsafeError):
            with script_install.installation_access(root):
                pytest.fail("后台线程尚未退出时安装锁提前释放")
    finally:
        release.set()

    with pytest.raises(asyncio.CancelledError):
        await task
    with script_install.installation_access(root):
        pass


def test_ledger_failed_replace_preserves_previous_owner(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "od"
    _record_allocated_slot(root, 1001, str(uuid4()))
    path = _allocated_ledger_path(root)
    original = path.read_bytes()

    def fail_replace(self, target):
        raise PermissionError("占用中")

    monkeypatch.setattr(type(path), "replace", fail_replace)
    with pytest.raises(PermissionError):
        _record_allocated_slot(root, 1002, str(uuid4()))
    assert path.read_bytes() == original
    assert list(path.parent.iterdir()) == [path]
    path.write_bytes(b"{")
    with pytest.raises(ValueError, match="台账不可读"):
        _record_allocated_slot(root, 1003, str(uuid4()))
    assert path.read_bytes() == b"{"


async def test_native_restore_protects_unwritten_session_slot(tmp_path, monkeypatch):
    from zzzod_adapter.config_context import ZzzOdContext
    from zzzod_adapter.recovery import ZzzOdRecovery
    from zzzod_adapter.tools.backup_archive import (
        archive_onedragon_backup,
        list_onedragon_backups,
    )

    work = tmp_path / "mas"
    work.mkdir()
    monkeypatch.chdir(work)
    root = tmp_path / "od"
    (root / "src").mkdir(parents=True)
    slot = instance_dir(root, 1001)
    slot.mkdir(parents=True)
    registry = root / "config" / "one_dragon.yml"
    registry.write_bytes(b"instance_list: [{idx: 1001, name: Original}]")
    account = slot / "game_account.yml"
    account.write_bytes(b"name: Original")
    archive_onedragon_backup(root)
    (stamp,) = list_onedragon_backups(root)
    registry.write_bytes(b"instance_list: []")
    account.write_bytes(b"name: Live")

    scripts = ConfigCollection.build([ZzzOdConfig])
    await scripts.activate()
    sid = scripts.add(ZzzOdConfig, payload={"info": {"root_path": str(root)}})
    await scripts.commit()
    users = scripts[sid].users
    uid = users.add(ZzzOdUserConfig)
    await users.commit()
    _record_allocated_slot(root, 1001, str(uid))
    context = ZzzOdContext(scripts, flush=config_manager.flush, add_user=AsyncMock())
    with pytest.raises(ValueError, match="本账号绑定"):
        await ZzzOdRecovery(context).restore_backup(
            str(sid), str(uid), stamp, "onedragon"
        )
    assert account.read_bytes() == b"name: Live"
