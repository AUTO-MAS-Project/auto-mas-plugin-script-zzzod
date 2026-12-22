"""通过真实集合删除、宿主数据清理及停用保留槽恢复历史。"""

import pytest
from app.config import ConfigCollection, config_manager
from app.config.errors import ConfigAggregateError
from app.core import Config, Plugin
from app.core.plugin.extensions import ScriptAdapterRuntime
from app.models.config import PluginRecord
from app.models.config.script import ScriptConfigCollection

from zzzod_adapter.adapter import ZzzOdAdapter
from zzzod_adapter.config import ZzzOdConfig, ZzzOdUserConfig
from zzzod_adapter.tools.backup_archive import mas_backup_root, recycle_backup_root


@pytest.mark.parametrize("via_disable", [False, True])
async def test_removal_preserves_shared_slots_and_recovery_history(
    tmp_path, monkeypatch, via_disable
):
    work = tmp_path / "mas"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setattr(Config, "data_path", work / "data")
    scripts = ScriptConfigCollection.build(ZzzOdConfig, file=work / "scripts.yaml")
    plans = ConfigCollection.build()
    queues = ConfigCollection.build()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    monkeypatch.setattr(Config, "PlanConfig", plans)
    monkeypatch.setattr(Config, "QueueConfig", queues)
    monkeypatch.setattr(Plugin, "script_types", {})

    root = tmp_path / "onedragon"
    (root / "src").mkdir(parents=True)
    slot_config = root / "config" / "12" / "game_account.yml"
    slot_config.parent.mkdir(parents=True)
    slot_config.write_bytes(b"slot content")
    (root / "config" / "one_dragon.yml").write_text(
        "instance_list: []\n", encoding="utf-8"
    )

    record = PluginRecord.build(info={"plugin_name": "zzzod_adapter"})
    adapter = ZzzOdAdapter(record=record)
    adapter.bind_runtime(ScriptAdapterRuntime(adapter))
    await adapter.pre_enable()
    for collection in (scripts, plans, queues):
        await collection.activate()
    try:
        uid = scripts.add(ZzzOdConfig, payload={"Info": {"RootPath": str(root)}})
        peer_uid = scripts.add(ZzzOdConfig, payload={"Info": {"RootPath": str(root)}})
        await scripts.commit()
        script = scripts[uid]
        peer = scripts[peer_uid]
        user_payload = {"Info": {"SlotIdx": 12, "Name": "恢复历史"}}
        first = script.users.add(ZzzOdUserConfig, payload=user_payload)
        second = script.users.add(ZzzOdUserConfig, payload=user_payload)
        sole = script.users.add(ZzzOdUserConfig, payload={"Info": {"SlotIdx": 13}})
        # 旧宿主未回写槽位时，删除仍需按台账清理本账号目录。
        from zzzod_adapter.slots import _record_allocated_slot

        unwritten = script.users.add(ZzzOdUserConfig)
        await script.users.commit()
        ledger_file = root / "config" / "1001" / "game_account.yml"
        ledger_file.parent.mkdir()
        ledger_file.write_bytes(b"unwritten")
        _record_allocated_slot(root, 1001, str(unwritten))
        await Config.del_user(str(uid), str(unwritten))
        assert not ledger_file.exists()
        history = mas_backup_root(str(uid), 12) / "20261204-213000" / "saved.yml"
        history.parent.mkdir(parents=True)
        history.write_bytes(b"backup content")
        sole_config = slot_config.parent.with_name("13") / "game_account.yml"
        sole_config.parent.mkdir()
        sole_config.write_bytes(b"unshared slot")
        sole_history = mas_backup_root(str(uid), 13) / "20261204-213000" / "saved.yml"
        sole_history.parent.mkdir(parents=True)
        sole_history.write_bytes(b"unshared backup")
        await Config.del_user(str(uid), str(sole))
        assert sole not in script.users
        assert not sole_config.exists()
        (archived_sole,) = (recycle_backup_root(root, 13) / "mas-backups").rglob(
            "saved.yml"
        )
        assert archived_sole.read_bytes() == b"unshared backup"

        lock = await peer.lock_x()
        try:
            with pytest.raises(ConfigAggregateError, match="正在运行"):
                await Config.del_user(str(uid), str(first))
        finally:
            await peer.unlock(lock)
        assert first in script.users
        assert slot_config.read_bytes() == b"slot content"
        assert history.read_bytes() == b"backup content"

        await Config.del_user(str(uid), str(first))
        assert first not in script.users
        assert second in script.users
        assert slot_config.is_file()
        assert history.is_file()

        with pytest.raises(RuntimeError, match="abort outer transaction"):
            async with config_manager.transaction():
                await Config.del_script(str(uid))
                assert uid not in scripts
                raise RuntimeError("abort outer transaction")
        assert uid in scripts
        assert history.read_bytes() == b"backup content"
        assert slot_config.read_bytes() == b"slot content"
        assert not tuple(
            (Config.data_path / "ZzzOdBackups" / "pending-removals").glob("*")
        )

        if via_disable:
            await adapter.system_disable()
        else:
            await Config.del_script(str(uid))
        assert uid not in scripts
        assert not (Config.data_path / str(uid)).exists()
        assert not slot_config.exists()
        archive = recycle_backup_root(root, 12)
        (recycled_history,) = (archive / "mas-backups").rglob("saved.yml")
        assert recycled_history.read_bytes() == b"backup content"
        (recycled_slot,) = archive.glob("*/game_account.yml")
        assert recycled_slot.read_bytes() == b"slot content"
    finally:
        await adapter.on_disable()
        config_manager.unregister_root(scripts)
