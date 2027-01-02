"""覆盖配置会话取消后的文件恢复和只看模式隔离。"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from auto_mas_core import TaskMode, UserExpander
from auto_mas_core.host.config import ConfigCollection
from auto_mas_core.host.models_task import TaskItem, TaskScriptItem, TaskUserItem

from zzzod_adapter import gui_session
from zzzod_adapter.config import ZzzOdConfig, ZzzOdUserConfig
from zzzod_adapter.tools import (
    find_active_instance,
    instance_dir,
    read_app_group,
    write_app_group,
)
from zzzod_adapter.tools.zzz_od_config import (
    write_game,
    write_game_account,
)


@pytest.mark.parametrize(
    ("worker_class", "mode", "source"),
    [
        (gui_session.ZzzOdConfigWorker, TaskMode.SCRIPT_CONFIG, "managed"),
        (gui_session.ZzzOdConfigWorker, TaskMode.SCRIPT_CONFIG, "script"),
        (gui_session.ZzzOdConfigWorker, TaskMode.SCRIPT_CONFIG, "native_user"),
        (gui_session.ZzzOdViewWorker, TaskMode.SCRIPT_VIEW, "managed"),
    ],
)
async def test_gui_session_restores_registry_and_view_skips_readback(
    tmp_path, monkeypatch, worker_class, mode, source
):
    native = source != "managed"
    work_dir = tmp_path / "mas"
    work_dir.mkdir()
    monkeypatch.chdir(work_dir)
    root = tmp_path / "onedragon"
    (root / "src").mkdir(parents=True)
    launcher = root / "OneDragon-RuntimeLauncher.exe"
    launcher.touch()
    slot_dir = instance_dir(root, 1001)
    slot_dir.mkdir(parents=True)
    registry = root / "config" / "one_dragon.yml"
    baseline = b"instance_list:\n  - idx: 1\n    name: Native\n    active: true\n"
    if source == "script":
        baseline = baseline.replace(b"true", b"false")
    baseline += "after_done: 关机\n".encode()
    registry.write_bytes(baseline)
    old_apps = [{"app_id": "mail", "enabled": False}]
    slot_apps = [{"app_id": "history", "enabled": True}]
    new_apps = [{"app_id": "coffee", "enabled": True}]
    write_app_group(slot_dir, slot_apps)
    scripts = ConfigCollection.build([ZzzOdConfig])
    await scripts.activate()
    sid = scripts.add(ZzzOdConfig, payload={"Info": {"RootPath": str(root)}})
    await scripts.commit()
    script = scripts[sid]
    uid = script.users.add(
        ZzzOdUserConfig,
        payload={
            "Info": {
                "SlotIdx": 1001,
                "Base": "native" if source == "native_user" else "independent",
            },
            "OneDragon": {"AppList": json.dumps(old_apps)},
        },
    )
    await script.users.commit()
    user_config = script.users[uid]
    initial_apps = user_config.one_dragon.app_list
    monkeypatch.setattr(gui_session, "Config", SimpleNamespace(ScriptConfig=scripts))

    task = TaskItem.build(payload={"info": {"mode": mode}})
    await task.activate()
    params = {"instance_idx": 1} if source == "script" else {}
    rid = task.scripts.add(
        TaskScriptItem, payload={"info": {"script_id": str(sid), "params": params}}
    )
    await task.scripts.commit()
    run = task.scripts[rid]
    target = "default" if source == "script" else str(uid)
    user_run_id = run.users.add(TaskUserItem, payload={"info": {"user_id": target}})
    await run.users.commit()
    user_run = run.users[user_run_id]

    class Expander(UserExpander):
        def build_worker(self, user, config, *, device=None):
            return worker_class(self, user, config, device=device)

    expander = Expander(run, script)
    shown = []
    started = asyncio.Event()
    kill = AsyncMock()

    async def open_process(path, **_kwargs):
        assert path == launcher
        assert find_active_instance(root)["idx"] == (1 if native else 1001)
        if not native:
            shown.extend(read_app_group(slot_dir))
            write_app_group(slot_dir, new_apps)
            write_game_account(slot_dir, {"game_region": "eu", "game_language": "en"})
            write_game(slot_dir, {"screen_size": "2560x1440"})
            assert b"after_done" not in registry.read_bytes()
        started.set()

    monkeypatch.setattr(
        gui_session,
        "ProcessManager",
        lambda: SimpleNamespace(open_process=open_process, kill=kill),
    )
    expander.start()
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
    finally:
        await expander.stop()

    assert expander.error is None
    kill.assert_awaited_once()
    assert user_run.status == "已取消"
    if native:
        if source == "script":
            assert find_active_instance(root) is None
        else:
            assert registry.read_bytes() == baseline
        assert user_config.one_dragon.app_list == initial_apps
        assert read_app_group(slot_dir) == slot_apps
        return

    assert registry.read_bytes() == baseline
    if mode == TaskMode.SCRIPT_VIEW:
        assert shown == slot_apps
        assert json.loads(user_config.one_dragon.app_list) == old_apps
    else:
        assert user_config.game_options.game_region == "eu"
        assert user_config.game_options.game_language == "en"
        assert user_config.game_options.screen_size == "2560x1440"
        assert "after_done" not in (await user_config.to_dict())["one_dragon"]
        assert shown == old_apps
        assert json.loads(user_config.one_dragon.app_list) == new_apps
