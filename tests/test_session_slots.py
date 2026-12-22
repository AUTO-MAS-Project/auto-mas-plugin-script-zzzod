"""同一份托管配置经本地入口和分身 used_slots RPC 分配后回读。"""

import asyncio
from contextlib import AsyncExitStack, nullcontext
from contextvars import copy_context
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
from zzzod_adapter.slots import (
    _record_allocated_slot,
    allocate_batch_slots,
    prepare_occupied_slots,
)
from zzzod_adapter.tools import instance_dir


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
    payload = {"info": {"root_path": str(root)}}
    sid, other = [scripts.add(ZzzOdConfig, payload=payload) for _ in range(2)]
    await scripts.commit()
    script, peer = scripts[sid], scripts[other]
    assert script.info.root_path == root
    peer.users.add(ZzzOdUserConfig, payload={"info": {"slot_idx": 1004}})
    # 模拟同安装活账号尚未写回 slot_idx、仅在台账登记的在用槽 1007。
    live_uid = peer.users.add(ZzzOdUserConfig, payload={"info": {"slot_idx": -1}})
    await peer.users.commit()
    _record_allocated_slot(root, 1007, str(live_uid))
    ids = [
        script.users.add(
            ZzzOdUserConfig, payload={"info": {"slot_idx": idx, "mode": "shared"}}
        )
        for idx in (-1, 1001, -1)
    ]
    await script.users.commit()
    task = TaskItem()
    await task.activate()
    rid = task.scripts.add(TaskScriptItem, payload={"info": {"script_id": str(sid)}})
    await task.scripts.commit()
    run = task.scripts[rid]
    for uid in ids:
        run.users.add(TaskUserItem, payload={"info": {"user_id": str(uid)}})
    await run.users.commit()
    users = tuple(run.users.values())

    async with AsyncExitStack() as stack:
        stack.push_async_callback(script.unlock, await script.lock_x(cascade=False))
        if busy:
            stack.push_async_callback(peer.unlock, await peer.lock_x())
        stack.enter_context(script_install.installation_access(root))
        if remote:
            runner = RemoteL3Runner(run, script)
            host_context = copy_context()

            class Bridge:
                statistics = set()

                async def call(self, method, **data):
                    return await asyncio.create_task(
                        runner.dispatch(method, data), context=host_context
                    )

            accounts = Accounts(Bridge(), ZzzOdUserConfig)
            entries_map = await stack.enter_async_context(accounts.group(users))
            with pytest.raises(SessionUnavailable):
                await accounts.used_slots([str(uuid4())])
            used_idxs = await accounts.used_slots([str(uid) for uid in ids])
            entries = tuple(entries_map[str(uid)] for uid in ids)
        else:
            entries = tuple(script.users[uid] for uid in ids)
            for entry in entries:
                stack.push_async_callback(entry.unlock, await entry.lock_x())
            used_idxs = prepare_occupied_slots(
                root, scripts=scripts, script_id=str(sid), exclude_uids=set(ids)
            )
        assert 1004 in used_idxs
        assert 1007 in used_idxs
        result = await allocate_batch_slots(
            root, entries, used_idxs, script_id=str(sid)
        )
        with pytest.raises(script_install.InstallUnsafeError):
            with script_install.installation_access(root):
                pytest.fail("安装锁提前释放")
    expected = [1005, 1001, 1006] if busy else [1002, 1001, 1005]
    assert result == dict(zip(map(str, ids), expected, strict=True))
    with script_install.installation_access(root):
        assert instance_dir(root, 1002).exists() is busy
        for idx in (1003, 1004):
            assert (
                instance_dir(root, idx) / "game_account.yml"
            ).read_bytes() == b"keep: true"
    await config_manager.flush()
    persisted = config_io.read_dict_file(path)["data"][str(sid)]
    reloaded = ZzzOdConfig.build(payload=persisted)
    await reloaded.activate()
    if remote:
        from app.execution_session import changes as session_changes

        # 旧版 dev6（#2630 前）白名单只放行旧字段 Info.SlotIdx；
        # 现行 dev 已改用通用投影差量写回，须严格校验 info.slot_idx 落盘。
        writable = getattr(session_changes, "writable", None)
        if writable is not None and not writable(entries[0], "info", "slot_idx"):
            assert [reloaded.users[uid].info.slot_idx for uid in ids] == [
                -1,
                1001,
                -1,
            ]
            return
    assert [reloaded.users[uid].info.slot_idx for uid in ids] == expected
