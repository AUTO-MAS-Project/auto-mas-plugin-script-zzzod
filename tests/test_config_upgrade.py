"""旧专项账号集合由插件接手后应保留身份和运行设置。"""

from uuid import UUID

import pytest
from auto_mas_core.adapters.script import ExecutionSessionCheckContext
from auto_mas_core.execution_session import ExecutionSessionSpec
from auto_mas_core.host.config import ConfigCollection, config_manager
from auto_mas_core.host.utils import IS_WINDOWS, dpapi_encrypt

from zzzod_adapter.adapter import ZzzOdAdapter
from zzzod_adapter.config import ZzzOdConfig


@pytest.mark.asyncio
async def test_execution_session_permission_and_default(monkeypatch):
    config = ZzzOdConfig.build()
    assert config.execution_session.target == "main"
    local = ExecutionSessionSpec.resolve("main", "local_user:test")
    assert (
        await ZzzOdAdapter.decl.execution_session_reason(
            config, ExecutionSessionCheckContext(local)
        )
        == "unsupported_config"
    )
    child = ExecutionSessionSpec.resolve("main", "child_session")
    monkeypatch.setattr("zzzod_adapter.adapter.is_admin", lambda: False)
    assert (
        await ZzzOdAdapter.decl.execution_session_reason(
            config, ExecutionSessionCheckContext(ExecutionSessionSpec())
        )
        is None
    )
    assert (
        await ZzzOdAdapter.decl.execution_session_reason(
            config, ExecutionSessionCheckContext(child)
        )
        == "unsupported_config"
    )
    monkeypatch.setattr("zzzod_adapter.adapter.is_admin", lambda: True)
    assert (
        await ZzzOdAdapter.decl.execution_session_reason(
            config, ExecutionSessionCheckContext(child)
        )
        is None
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "credentials",
    [
        None,
        pytest.param(
            ("migration@example.invalid", "synthetic migration password"),
            marks=pytest.mark.skipif(not IS_WINDOWS, reason="仅 Windows 支持 DPAPI"),
        ),
    ],
    ids=["settings", "dpapi"],
)
async def test_activate_legacy_accounts(monkeypatch, credentials):
    for name in ("games", "PlanConfig"):
        try:
            config_manager.get_collection(name)
        except LookupError:
            monkeypatch.setitem(
                config_manager._collections, name, ConfigCollection.build()
            )

    uid = UUID("1babee9d-5a64-4d33-b9a3-702bf5fb7ced")
    payload = {
        "Info": {"Name": "Old manager"},
        "execution_session": {"target": "child_session"},
        "UserData": {
            "order": [{"uid": str(uid), "type": "ZzzOdUserConfig"}],
            "data": {
                str(uid): {
                    "Info": {
                        "Name": "Old account",
                        "Mode": "native",
                        "Status": False,
                        "SlotIdx": 1001,
                    },
                    "Data": {"ProxyTimes": 7, "LauncherLastGood": "集成"},
                    "Notify": {"PushLogMode": "逐条"},
                }
            },
        },
    }
    if credentials is not None:
        login, password = credentials
        cipher = f"DPAPI:{dpapi_encrypt(password)}"
        payload["UserData"]["data"][str(uid)]["Game"] = {
            "Account": login,
            "Password": cipher,
        }
    config = ZzzOdConfig.build(payload=payload)
    await config.activate()
    assert config.info.name == "Old manager"
    assert config.execution_session.target == "child_session"
    assert [entry.uid for entry in config.users.values()] == [uid]
    user = config.users[uid]
    assert user.info.name == "Old account"
    assert not user.info.enabled
    assert user.info.mode == "native"
    assert not user.info.if_quick_config
    assert user.info.slot_idx == 1001
    assert user.data.proxy_times == 7
    assert user.data.launcher_last_good == "集成"
    assert user.notify.push_log_mode == "逐条"
    assert "UserData" in payload

    persisted = await config.to_dict()
    assert "UserData" not in persisted
    if credentials is not None:
        saved = persisted["users"]["data"][str(uid)]["info"]
        assert saved["id"].startswith("DPAPI:")
        assert saved["password"] == cipher
    reloaded = ZzzOdConfig.build(payload=persisted)
    await reloaded.activate()
    assert reloaded.execution_session.target == "child_session"
    assert reloaded.users[uid].info.slot_idx == 1001
    assert reloaded.users[uid].notify.push_log_mode == "逐条"
    if credentials is not None:
        assert reloaded.users[uid].info.id == login
        assert reloaded.users[uid].info.password == password


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options",
    [
        {
            "Game": {
                "Enabled": False,
                "AccountSwitch": "多实例切换",
                "CloseOnFinish": True,
            }
        },
        {
            "game_options": {
                "enabled": False,
                "launch_before_task": False,
                "account_switch": "多实例切换",
                "close_on_finish": True,
                "wait_time": 33,
                "arguments": "test",
                "path": None,
            }
        },
    ],
)
async def test_migrate_game_management(options):
    config = ZzzOdConfig.build(payload=options)
    await config.activate()
    assert config.run.account_switch == "多实例切换"
    assert not config.run.close_on_manual_stop
    saved = await config.to_dict()
    assert "Game" not in saved and "game_options" not in saved
    assert saved["run"]["account_switch"] == "多实例切换"
    reloaded = ZzzOdConfig.build(
        payload={
            **options,
            "run": {"account_switch": "单实例切换", "close_on_manual_stop": True},
        }
    )
    await reloaded.activate()
    assert reloaded.run.account_switch == "单实例切换"
    assert reloaded.run.close_on_manual_stop
