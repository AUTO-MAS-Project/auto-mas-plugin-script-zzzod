"""单账号和多实例代理共用宿主调度生命周期。"""

import asyncio
import json
from contextlib import asynccontextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import yaml
from auto_mas_core import GameEntry, History, Plugin, UserExpander
from auto_mas_core.host.config import ConfigCollection, config_manager
from auto_mas_core.host.models_task import (
    SessionSummary,
    TaskItem,
    TaskScriptItem,
    TaskUserItem,
)
from auto_mas_core.log_flow import Node

from zzzod_adapter import auto_proxy
from zzzod_adapter.config import ZzzOdConfig, ZzzOdUserConfig
from zzzod_adapter.expander import ZzzOdExpander
from zzzod_adapter.tools import instance_dir, write_app_group


@pytest.mark.parametrize("status", ["running", "cancelled", "error", "success"])
@pytest.mark.parametrize("mode", ["汇总", "逐条", "关闭"])
async def test_report_renders_details_once(tmp_path, monkeypatch, status, mode):
    monkeypatch.chdir(tmp_path)
    task = TaskItem()
    await task.activate()
    rid = task.scripts.add(TaskScriptItem, payload={"info": {"name": "一条龙"}})
    await task.scripts.commit()
    run = task.scripts[rid]
    uid = run.users.add(TaskUserItem, payload={"info": {"name": "账号 A"}})
    await run.users.commit()
    user = run.users[uid]
    expander = ZzzOdExpander(run, ZzzOdConfig())
    await expander.prepare()
    reason = "任务被用户手动中止" if status == "cancelled" else "任务结束"
    await expander.record_user_state(
        user, status="已取消" if status == "cancelled" else "完成", reason=reason
    )
    summary = SessionSummary(
        reason="complete",
        nodes=(
            Node(
                sequence=1,
                node_type="应用",
                text="邮件",
                status="success",
                source="file",
            ),
            Node(
                sequence=2, node_type="剩余体力", text="🔋 剩余体力: 51", source="file"
            ),
        ),
    )
    await user.record_log_analysis(summary)
    expander.log_report.record(user, mode, summary)
    await task.set_state(status=status)
    send = AsyncMock()
    monkeypatch.setattr("app.core.Notify.push_proxy_result", send)
    await expander.finish()
    send.assert_awaited_once()
    result = send.await_args.kwargs["report"].result
    assert result.count("邮件") == (mode != "关闭")
    assert result.count("🔋 剩余体力: 51") == (mode != "关闭")
    assert result.count("账号 A") == 1
    assert result.splitlines() == [
        f"账号 A: {user.info.result}",
        *expander.log_report.details_for(user),
    ]
    assert run.info.result.count("邮件") == (status != "running" and mode != "关闭")
    assert result.count(reason) == 1


@pytest.mark.parametrize(
    ("grouped", "cancel", "fail_second", "split_targets", "native_second", "fault"),
    [
        (False, False, False, False, False, None),
        (False, True, False, False, False, None),
        (True, False, False, False, False, None),
        (True, True, False, False, False, None),
        (True, False, True, False, False, None),
        (True, False, False, False, False, "fail-first"),
        (True, False, True, False, False, "retry-timeout"),
        (True, False, True, False, False, "retry-failure"),
        (True, False, True, True, False, None),
        (True, False, False, True, False, None),
        (True, False, False, True, "injected-shutdown", None),
        (True, False, True, True, "injected-shutdown", None),
        (True, False, False, True, "native-shutdown", None),
        (False, True, False, False, False, "early-cancel"),
        (False, True, False, False, False, "stop-close"),
        (False, True, False, False, False, "cancel-during-log-publish"),
        (False, False, False, False, False, "capture-failed"),
        (False, False, False, False, False, "restore-failed"),
        (True, False, False, False, False, "group-restore-failed"),
        (True, False, False, False, False, "close-failed"),
        (True, False, False, False, False, "view-restore-failed"),
        (False, False, False, False, False, "fatal-log"),
        (True, False, False, False, False, "missing-credentials"),
        (True, False, False, False, False, "no-tasks"),
    ],
)
async def test_worker_persists_result_or_restores_on_cancel(
    tmp_path,
    monkeypatch,
    grouped,
    cancel,
    fail_second,
    split_targets,
    native_second,
    fault,
):
    retry = fault in ("retry-timeout", "retry-failure")
    if retry:
        sleep = asyncio.sleep

        async def skip_retry_delay(seconds):
            await sleep(0 if seconds == 10 else seconds)

        monkeypatch.setattr(asyncio, "sleep", skip_retry_delay)
    work_dir = tmp_path / "mas"
    work_dir.mkdir()
    monkeypatch.chdir(work_dir)
    root = tmp_path / "onedragon"
    catalog = root / "src" / "zzz_od" / "application"
    catalog.mkdir(parents=True)
    (catalog / "mail_const.py").write_text('APP_ID = "mail"\nAPP_NAME = "Mail"\n')
    launcher = root / "OneDragon-RuntimeLauncher.exe"
    launcher.touch()
    slot = instance_dir(root, 1001)
    slot.mkdir(parents=True)
    write_app_group(slot, [{"app_id": "previous", "enabled": True}])
    registry = root / "config" / "one_dragon.yml"
    original = b"instance_list:\n  - idx: 1\n    name: Native\n    active: true\n"
    if native_second == "native-shutdown":
        original += "after_done: 关机\n".encode()
    registry.write_bytes(original)
    if split_targets:
        collections = dict(config_manager._collections)
        collections.pop("games", None)
        monkeypatch.setattr(config_manager, "_collections", collections)
        games = ConfigCollection.build([GameEntry], name="games")
        await games.activate()
        game_id = games.add(GameEntry, payload={"info": {"type": "client"}})
        await games.commit()
    scripts = ConfigCollection.build([ZzzOdConfig])
    await scripts.activate()
    sid = scripts.add(
        ZzzOdConfig,
        payload={
            "Info": {"RootPath": str(root)},
            "Game": {
                "CloseOnFinish": False,
                "AccountSwitch": "多实例切换" if grouped else "单实例切换",
            },
            "Run": {"RunTimesLimit": 2 if retry else 1, "failure_replay_enabled": True},
            "run": {"close_on_manual_stop": fault == "stop-close"},
        },
    )
    await scripts.commit()
    script = scripts[sid]
    task = TaskItem()
    await task.activate()
    rid = task.scripts.add(TaskScriptItem, payload={"info": {"script_id": str(sid)}})
    await task.scripts.commit()
    run = task.scripts[rid]
    accounts = []
    users = []
    slots = [slot]
    if grouped:
        second_slot = instance_dir(root, 1 if native_second else 1002)
        second_slot.mkdir()
        if native_second:
            (second_slot / "game_account.yml").write_text("game_path: game.exe\n")
        slots.append(second_slot)
    hooks = AsyncMock()
    monkeypatch.setattr(auto_proxy, "execute_script_task", hooks)
    for index, directory in enumerate(slots, start=1):
        hook = tmp_path / f"hook-{index}.cmd"
        hook.touch()
        game = {"game_id": game_id} if split_targets and index == 2 else {}
        uid = script.users.add(
            ZzzOdUserConfig,
            payload={
                "game": game,
                "Info": {
                    "Base": "native" if native_second and index == 2 else "shared",
                    "Name": f"Account{index}",
                    "SlotIdx": int(directory.name),
                    "RemainedDay": 3,
                    "IfScriptBeforeTask": True,
                    "IfScriptAfterTask": True,
                    "ScriptBeforeTask": str(hook),
                    "ScriptAfterTask": str(hook),
                    "Id": ""
                    if index == 2 and fault == "missing-credentials"
                    else f"fixture-{index}",
                    "Password": "fixture-password",
                },
                "OneDragon": {
                    "AppList": json.dumps(
                        []
                        if index == 2 and fault == "no-tasks"
                        else [{"app_id": "mail", "enabled": True}]
                    ),
                    "AfterDone": "关机"
                    if split_targets
                    and index == 1
                    and native_second != "native-shutdown"
                    else "关闭游戏",
                },
                "Notify": {"PushLogMode": "关闭" if index == 2 else "汇总"},
            },
        )
        await script.users.commit()
        accounts.append(script.users[uid])
        assert "after_done" not in (await script.users[uid].to_dict())["one_dragon"]
        urid = run.users.add(
            TaskUserItem,
            payload={"info": {"user_id": str(uid), "name": f"Account{index}"}},
        )
        await run.users.commit()
        users.append(run.users[urid])

    device = SimpleNamespace(
        control=SimpleNamespace(
            config=SimpleNamespace(
                info=SimpleNamespace(
                    type="client", path=tmp_path / "ZenlessZoneZero.exe", wait_time=60
                )
            )
        ),
        open=AsyncMock(),
        close=AsyncMock(),
    )
    if fault == "close-failed":
        device.close.side_effect = RuntimeError("无法关闭游戏")
    acquire = AsyncMock(return_value=(None, device))
    monkeypatch.setattr("app.task.user_expander.acquire_configured_device", acquire)
    monkeypatch.setattr("zzzod_adapter.expander.acquire_configured_device", acquire)
    monkeypatch.setattr(auto_proxy, "wait_process_window_ready", AsyncMock())
    expander = ZzzOdExpander(run, script)
    monkeypatch.setattr(History, "record", AsyncMock())
    replay = AsyncMock(
        return_value=SimpleNamespace(path=tmp_path / "replay.mp4", archive_mode="copy")
    )
    lookup = Plugin.services.get
    monkeypatch.setattr(
        Plugin.services,
        "get",
        lambda key, *args: replay if key == "obs.save_replay" else lookup(key, *args),
    )
    ready = asyncio.Event()
    publishing = asyncio.Event()
    monitor_stopped = asyncio.Event()
    capture_closed = asyncio.Event()
    running = True
    launched_slots = []

    async def launch(path, *args, **_kwargs):
        nonlocal running
        running = True
        assert path == launcher
        assert "--close-game" not in args and "--shutdown" not in args
        assert device.open.await_count > 0
        if native_second:
            assert accounts[1 if launched_slots else 0].is_locked
        else:
            assert registry.read_bytes() != original
            assert all(account.is_locked for account in accounts)
        shutdown.assert_not_awaited()
        if "--instance" in args:
            launched_slots.append(
                tuple(map(int, args[args.index("--instance") + 1].split(",")))
            )
        else:
            active = yaml.safe_load(registry.read_bytes())["instance_list"]
            launched_slots.append(tuple(row["idx"] for row in active if row["active"]))
        if fault == "early-cancel":
            ready.set()

    def failed(i):
        return (fail_second and i == 1) or (fault == "fail-first" and i == 0)

    async def monitor(_path, started_at, _offset):
        nonlocal running
        if fault == "retry-timeout" and len(launched_slots) == 2:
            raise TimeoutError("重试监控中断")
        for i, directory in enumerate(slots):
            if int(directory.name) not in launched_slots[-1]:
                continue
            if log_monitor.on_raw_line is not None:
                log_monitor.on_raw_line(f"开始加载实例配置 {directory.name}")
                if fault != "fatal-log":
                    terminal = "失败 返回状态 测试失败" if failed(i) else "成功"
                    log_monitor.on_raw_line(f"指令[ Mail ] 执行{terminal}")
        if fault == "fatal-log":
            await log_callback(["运行应用 one_dragon 失败\n"], started_at)
        elif not cancel:
            for i, directory in enumerate(slots):
                if int(directory.name) not in launched_slots[-1]:
                    continue
                records = directory / "app_run_record"
                records.mkdir(exist_ok=True)
                status = 2 if failed(i) else 1
                (records / "mail.yml").write_text(f"run_status: {status}\n")
            running = False
            await log_callback(
                [f"开始加载实例配置 {idx}\n" for idx in launched_slots[-1]]
                + (["指令[ Mail ] 执行失败 返回状态 测试失败\n"] if retry else [])
                + ["completed\n"],
                started_at,
            )
        ready.set()

    def monitor_factory(_time_range, _time_format, callback):
        nonlocal log_callback, log_monitor
        log_callback = callback
        log_monitor = SimpleNamespace(
            start_monitor_file=monitor,
            stop=AsyncMock(side_effect=monitor_stopped.set),
            on_raw_line=None,
            on_raw_incomplete=None,
        )
        return log_monitor

    async def is_running():
        return running

    async def kill():
        nonlocal running
        if not native_second:
            assert registry.read_bytes() != original
            assert all(account.is_locked for account in accounts)
        if fault == "fatal-log" and running:
            running = False
            if log_monitor.on_raw_line is not None:
                log_monitor.on_raw_line("指令[ Mail ] 执行成功")

    shutdown = AsyncMock()
    monkeypatch.setattr(
        "auto_mas_core.host.utils_common_process_runner.create_subprocess", shutdown
    )

    log_callback = None
    log_monitor = None
    monkeypatch.setattr(auto_proxy, "Config", SimpleNamespace(ScriptConfig=scripts))
    monkeypatch.setattr(auto_proxy, "LogMonitor", monitor_factory)
    monkeypatch.setattr(
        auto_proxy,
        "ProcessManager",
        lambda **_kwargs: SimpleNamespace(
            open_process=launch, is_running=is_running, kill=kill
        ),
    )
    monkeypatch.setattr(
        auto_proxy, "process", SimpleNamespace(kill_process=AsyncMock())
    )
    monkeypatch.setattr(
        auto_proxy, "Notify", SimpleNamespace(push_statistics_report=AsyncMock())
    )

    report = AsyncMock()
    monkeypatch.setattr("app.core.Notify.push_proxy_result", report)

    if fault == "cancel-during-log-publish":
        publish = TaskUserItem.publish_log_analysis
        analyze = auto_proxy.analyze_logs

        async def block_live_publish(user, *, nodes, close_reason):
            if close_reason is None and nodes:
                publishing.set()
                await asyncio.Future()
            await publish(user, nodes=nodes, close_reason=close_reason)

        @asynccontextmanager
        async def observe_capture(*args, **kwargs):
            async with analyze(*args, **kwargs) as analysis:
                yield analysis
            capture_closed.set()

        monkeypatch.setattr(TaskUserItem, "publish_log_analysis", block_live_publish)
        monkeypatch.setattr(auto_proxy, "analyze_logs", observe_capture)

    if fault == "capture-failed":

        @asynccontextmanager
        async def unavailable(*args, **kwargs):
            raise ValueError("模拟采集启动失败")
            yield

        monkeypatch.setattr(auto_proxy, "analyze_logs", unavailable)
    if fault == "restore-failed":
        monkeypatch.setattr(
            auto_proxy, "restore_instance", Mock(side_effect=OSError("模拟还原失败"))
        )
    if fault == "group-restore-failed":
        restore = auto_proxy.restore_instance

        def restore_slot(path, slot_idx, backup):
            if slot_idx == 1002:
                raise OSError("模拟第二槽还原失败")
            restore(path, slot_idx, backup)

        monkeypatch.setattr(auto_proxy, "restore_instance", restore_slot)
    restore_slots = None
    if fault == "view-restore-failed":
        restore_view = auto_proxy.restore_instance_view

        def restore_view_after_run(path):
            if launched_slots:
                raise OSError("模拟实例列表还原失败")
            restore_view(path)

        monkeypatch.setattr(auto_proxy, "restore_instance_view", restore_view_after_run)
        restore_slots = Mock(wraps=auto_proxy.restore_instance)
        monkeypatch.setattr(auto_proxy, "restore_instance", restore_slots)

    expander.start()
    try:
        await asyncio.wait_for(ready.wait(), timeout=5)
        if fault == "cancel-during-log-publish":
            await asyncio.wait_for(publishing.wait(), timeout=5)
            running = False
            await log_callback(["completed\n"], auto_proxy.datetime.now().astimezone())
            await asyncio.wait_for(monitor_stopped.wait(), timeout=5)
        elif cancel and fault != "early-cancel":
            async with asyncio.timeout(5):
                while not all(user.log_analysis.nodes for user in users):
                    await asyncio.sleep(0.01)
            assert all(user.log_analysis.close_reason is None for user in users)
        if not cancel:
            await asyncio.wait_for(expander.accomplish.wait(), timeout=5)
    finally:
        await expander.stop()

    participants = 1 if fault in ("missing-credentials", "no-tasks") else len(users)
    assert sorted(
        (call.args[0].name, call.args[1]) for call in hooks.await_args_list
    ) == sorted(
        (f"hook-{i + 1}.cmd", phase)
        for i in range(participants)
        for phase in ("脚本前任务", "脚本后任务")
    )
    if cancel and fault != "stop-close":
        device.close.assert_not_awaited()
    else:
        assert device.open.await_count == device.close.await_count
    if fault == "close-failed":
        # 关闭客户端属于宿主收尾，不能丢失已经确认的各账号历史或吞掉关闭错误。
        records = [call.args[0] for call in History.record.await_args_list]
        assert {r.username: r.status for r in records} == {
            u.name: "success" for u in users
        }
        assert all(account.data.proxy_times == 1 for account in accounts)
        assert all(not account.is_locked for account in accounts)
        assert registry.read_bytes() == original
        assert run.info.status == "异常" and "无法关闭游戏" in users[0].info.result
        return
    if fault == "retry-timeout":
        assert len(launched_slots) == 2
        replay.assert_not_awaited()
        records = [call.args[0] for call in History.record.await_args_list]
        # 宿主 on_crash 会另加一条异常日志，已判定的首轮历史仍应保留。
        lead = [r for r in records if r.username == users[0].name]
        assert lead[0].status == "success"
        assert any(
            r.status == "error" and "重试监控中断" in r.message for r in lead[1:]
        )
        assert [r.status for r in records if r.username == users[1].name] == ["error"]
        assert not any(r.attachments for r in records)
        return
    assert expander.error is None
    if grouped and not cancel:
        assert expander.script_info._plugin_has_admitted_user is True
    if fault == "cancel-during-log-publish":
        assert capture_closed.is_set()
    report.assert_awaited_once()
    result = report.await_args.kwargs["report"]
    excluded_second = fault in ("missing-credentials", "no-tasks")
    failed_count = int(
        fail_second
        or fault
        in (
            "fail-first",
            "restore-failed",
            "fatal-log",
            "missing-credentials",
            "group-restore-failed",
        )
    )
    if fault == "view-restore-failed":
        failed_count = len(users)
    assert result.completed_count == (
        0 if cancel else len(users) - failed_count - (fault == "no-tasks")
    )
    assert result.uncompleted_count == (len(users) if cancel else failed_count)
    if grouped and fault is None:
        first, second = result.result.split("\n\n")
        assert first.startswith(f"{users[0].name}: ")
        assert "✅ 成功: Mail" in first
        assert second == f"{users[1].name}: {users[1].info.result}"
    if fault in ("early-cancel", "capture-failed"):
        assert "⚠️ 节点采集不完整" in result.result
    if fault == "restore-failed":
        assert "恢复一条龙配置失败" in result.result
        assert "Success!" not in result.result
    if fault == "group-restore-failed":
        assert "模拟第二槽还原失败" in result.result
    if restore_slots is not None:
        assert {call.args[1] for call in restore_slots.call_args_list} == {1001, 1002}
        assert "模拟实例列表还原失败" in result.result
    if fault == "fail-first":
        assert "❌ 失败: Mail" in result.result
    elif not cancel and fault != "capture-failed":
        assert "✅ 成功: Mail" in result.result
        assert "测试失败" not in result.result
        assert "【Account2】" not in result.result
    if fault != "view-restore-failed":
        assert registry.read_bytes() == original
    assert not any(account.is_locked for account in accounts)
    expected_launches = (
        [(1001,), (int(slots[1].name),)]
        if split_targets
        else [
            tuple(
                int(directory.name)
                for directory in (slots[:1] if excluded_second else slots)
            )
        ]
    )
    if retry:
        expected_launches *= 2
    assert launched_slots == expected_launches
    shutdown.assert_not_awaited()
    records = [call.args[0] for call in History.record.await_args_list]
    recorded = [record.username for record in records]
    if fail_second:
        replay.assert_awaited_once_with()
        assert [
            (record.username, item.role)
            for record in records
            for item in record.attachments
        ] == [(users[1].name, "failure_replay")]
    elif cancel or fault in (None, "fail-first"):
        replay.assert_not_awaited()
    expected_users = users[:1] if cancel or excluded_second else users
    if retry:
        expected_users = expected_users * 2
        failures = [r for r in records if r.username == users[1].name]
        assert [len(r.attachments) for r in failures] == [0, 1]
    assert sorted(recorded) == sorted(user.name for user in expected_users)
    # 每个实际参与的账号按自己的最终结果投递一次，重试和同组失败不串号。
    notifications = auto_proxy.Notify.push_statistics_report.await_args_list
    recipients = users[:1] if cancel or excluded_second else users
    assert len(notifications) == len(recipients)
    for call, user, account in zip(notifications, recipients, accounts):
        assert call.kwargs["user_config"] is account
        payload = call.kwargs["payload"]
        assert user.info.name in payload.title
        assert ("|√|" in payload.title) == (user.info.status == "完成")
        assert ("代理任务全部完成" in payload.text) == (user.info.status == "完成")
    for i, (user, account) in enumerate(zip(users, accounts, strict=True)):
        if i == 1 and excluded_second:
            assert not user.log_analysis.nodes
            if fault == "missing-credentials":
                assert user.status == "异常"
                assert user.log_analysis.close_reason == "worker_error"
            else:
                assert user.status == "跳过"
                assert user.log_analysis.close_reason is None
            assert account.data.proxy_times == 0
            continue
        incomplete = fault in ("early-cancel", "capture-failed")
        assert user.log_analysis.close_reason == (
            "worker_error" if incomplete else "complete"
        )
        assert [(node.status, node.text) for node in user.log_analysis.nodes] == (
            []
            if incomplete
            else [("failed", "Mail（测试失败）")]
            if failed(i)
            else [("success", "Mail")]
        )
        if cancel:
            assert user.status == "已取消"
            assert account.data.proxy_times == 0
            assert account.info.remained_day == 3
        elif (
            failed(i)
            or (i == 1 and fault == "group-restore-failed")
            or fault
            in (
                "restore-failed",
                "view-restore-failed",
                "fatal-log",
            )
        ):
            assert user.status == "异常"
            assert account.data.proxy_times == 0
            assert account.info.remained_day == 3
            assert account.data.last_proxy_status == "失败"
        else:
            assert user.status == "完成"
            assert account.data.proxy_times == 1
            assert account.info.remained_day == 2
    if not cancel and not failed_count:
        assert accounts[0].data.launcher_last_good == "集成"


@pytest.mark.parametrize("route", ["desktop", "single_lease", "group_lease"])
@pytest.mark.parametrize("status", ["异常", "已取消"])
@pytest.mark.parametrize("mode", ["逐条", "汇总", "关闭"])
async def test_missing_node_report_uses_run_account_mode(
    tmp_path, monkeypatch, route, status, mode
):
    monkeypatch.chdir(tmp_path)
    scripts = ConfigCollection.build([ZzzOdConfig])
    await scripts.activate()
    sid = scripts.add(
        ZzzOdConfig,
        payload={
            "Game": {
                "AccountSwitch": "多实例切换"
                if route == "group_lease"
                else "单实例切换"
            }
        },
    )
    await scripts.commit()
    script = scripts[sid]
    uid = script.users.add(
        ZzzOdUserConfig,
        payload={"info": {"mode": "independent"}, "notify": {"push_log_mode": mode}},
    )
    await script.users.commit()
    entry = script.users[uid]
    task = TaskItem()
    await task.activate()
    rid = task.scripts.add(TaskScriptItem, payload={"info": {"script_id": str(sid)}})
    await task.scripts.commit()
    run = task.scripts[rid]
    urid = run.users.add(
        TaskUserItem, payload={"info": {"user_id": str(uid), "name": "账号 A"}}
    )
    await run.users.commit()
    user = run.users[urid]
    expander = ZzzOdExpander(run, script)
    # 不启动真实 worker：复现租约到手后、日志尚未采集时的终态。
    monkeypatch.setattr("zzzod_adapter.expander.ZzzOdAutoProxyWorker", Mock())

    async def end_before_capture():
        await user.set_state(status=status)

    @asynccontextmanager
    async def single_lease(requested):
        assert requested is user
        yield entry

    @asynccontextmanager
    async def group_lease(requested):
        assert requested == (user,)
        yield {str(uid): entry}

    async def dispatch_one(self, users):
        assert users == (user,)
        if self.account_scope is None:
            self.build_worker(user, entry)
            await end_before_capture()
        else:
            async with self.account_scope(user):
                await end_before_capture()

    async def dispatch_group(users):
        assert users == (user,)
        await end_before_capture()

    monkeypatch.setattr(UserExpander, "dispatch_users", dispatch_one)
    if route == "single_lease":
        expander.account_scope = single_lease
    elif route == "group_lease":
        expander.account_scope = single_lease
        expander.account_group_scope = group_lease
        monkeypatch.setattr(expander, "_dispatch_instances", dispatch_group)

    report = AsyncMock()
    monkeypatch.setattr("app.core.Notify.push_proxy_result", report)
    await expander.prepare()
    await expander.dispatch_users((user,))

    # 两种租约都已退出。账号设置随后改变，不应影响已运行这一轮。
    entry.notify.push_log_mode = "逐条" if mode == "关闭" else "关闭"
    if route != "desktop":
        monkeypatch.setattr(
            expander, "resolve_user", Mock(side_effect=AssertionError("租约已释放"))
        )
    await expander.finish()
    assert user.status == status
    assert user.log_analysis.close_reason == "worker_error"
    report.assert_awaited_once()
    payload = report.await_args.kwargs["report"]
    assert payload.result.count("⚠️ 节点采集不完整") == (mode != "关闭")


async def test_device_failure_preserves_locked_report_mode(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scripts = ConfigCollection.build([ZzzOdConfig])
    await scripts.activate()
    sid = scripts.add(ZzzOdConfig, payload={"Game": {"Enabled": True}})
    await scripts.commit()
    script = scripts[sid]
    task = TaskItem()
    await task.activate()
    rid = task.scripts.add(TaskScriptItem, payload={"info": {"script_id": str(sid)}})
    await task.scripts.commit()
    run = task.scripts[rid]
    entries = []
    users = []
    for mode in ("汇总", "关闭"):
        uid = script.users.add(
            ZzzOdUserConfig,
            payload={
                "game": {"game_id": "-"},
                "info": {"remained_day": 3},
                "notify": {"push_log_mode": mode},
            },
        )
        await script.users.commit()
        entries.append(script.users[uid])
        urid = run.users.add(TaskUserItem, payload={"info": {"user_id": str(uid)}})
        await run.users.commit()
        users.append(run.users[urid])

    async def unavailable(entry, **_kwargs):
        assert entry.is_locked
        if entry is entries[1]:
            assert not entries[0].is_locked
            entries[0].notify.push_log_mode = "关闭"
            await entries[0].commit()
        raise ValueError("模拟设备不可用")

    from app.task import user_expander as dispatch

    monkeypatch.setattr(dispatch, "acquire_configured_device", unavailable)
    monkeypatch.setattr(dispatch, "record_resource_failure", AsyncMock())
    report = AsyncMock()
    monkeypatch.setattr("app.core.Notify.push_proxy_result", report)
    expander = ZzzOdExpander(run, script)
    await expander.prepare()
    await expander.dispatch_users(tuple(users))
    await expander.finish()

    assert [user.status for user in users] == ["异常", "异常"]
    assert entries[0].notify.push_log_mode == "关闭"
    report.assert_awaited_once()
    assert report.await_args.kwargs["report"].result.count("⚠️ 节点采集不完整") == 1


@pytest.mark.parametrize(
    "queued,previous_day", [(True, False), (True, True), (False, False)]
)
async def test_native_daily_limit(tmp_path, monkeypatch, queued, previous_day):
    # 东四区刚跨日时，持久化的 UTC 日期仍为前一天。
    class Clock(auto_proxy.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 27, 1, tzinfo=auto_proxy.UTC4).astimezone(tz)

    monkeypatch.setattr(auto_proxy, "datetime", Clock)
    work = tmp_path / "mas"
    work.mkdir()
    monkeypatch.chdir(work)
    root = tmp_path / "onedragon"
    (root / "src").mkdir(parents=True)
    (root / "OneDragon-RuntimeLauncher.exe").touch()
    scripts = ConfigCollection.build([ZzzOdConfig])
    await scripts.activate()
    sid = scripts.add(
        ZzzOdConfig,
        payload={"info": {"root_path": str(root)}, "run": {"proxy_times_limit": 1}},
    )
    await scripts.commit()
    script = scripts[sid]
    uid = script.users.add(
        ZzzOdUserConfig,
        payload={
            "info": {"mode": "native"},
            "data": {
                "proxy_times": 1,
                "last_proxy_date": Clock(
                    2026, 12, 26 if previous_day else 27, 0, 30, tzinfo=auto_proxy.UTC4
                ),
            },
        },
    )
    await script.users.commit()
    task = TaskItem()
    await task.activate()
    rid = task.scripts.add(TaskScriptItem)
    await task.scripts.commit()
    run = task.scripts[rid]
    if queued:
        run._run_days = ("日",)
    user_id = run.users.add(TaskUserItem, payload={"info": {"user_id": str(uid)}})
    await run.users.commit()
    user = run.users[user_id]
    worker = ZzzOdExpander(run, script).build_worker(user, script.users[uid])
    try:
        reason = await worker.check()
        if queued and not previous_day:
            assert reason is None
            assert user.info.status == "跳过"
            assert "上限" in user.info.result
            await worker.prepare()
            await worker.main_logic()
        else:
            assert reason and "没有可运行的实例" in reason
            assert user.info.status != "跳过"
    finally:
        await worker.finish()
    assert script.users[uid].data.proxy_times == (0 if previous_day else 1)


async def test_prepare_requires_client_binding():
    worker = object.__new__(auto_proxy.ZzzOdAutoProxyWorker)
    worker._skip_reason = ""
    worker.device = None
    with pytest.raises(ValueError, match="未绑定游戏客户端"):
        await worker.prepare()


@pytest.fixture
def stop_worker(monkeypatch, tmp_path):
    worker = object.__new__(auto_proxy.ZzzOdAutoProxyWorker)
    worker.run_complete = True
    worker.cancelled = False
    worker.launcher_exe_path = tmp_path / "launcher.exe"
    manager = SimpleNamespace(clear=AsyncMock(), kill=AsyncMock())
    worker.launcher_process_manager = manager
    worker.task_info = SimpleNamespace(info=SimpleNamespace(status="running"))
    worker.script_config = SimpleNamespace(
        run=SimpleNamespace(close_on_manual_stop=False)
    )
    worker.device = SimpleNamespace(close=AsyncMock())
    worker._game_close_pending = True
    monkeypatch.setattr(auto_proxy, "point", Mock())
    monkeypatch.setattr(
        auto_proxy,
        "process",
        SimpleNamespace(
            is_process_stopped=AsyncMock(return_value=False), kill_process=AsyncMock()
        ),
    )
    return worker


async def test_success_waits_for_launcher_and_closes_game(stop_worker, monkeypatch):
    monkeypatch.setattr(auto_proxy, "_GRACEFUL_EXIT_POLL_SECONDS", 0)
    auto_proxy.process.is_process_stopped.side_effect = [False, True]

    await stop_worker._stop_after_run()

    assert auto_proxy.process.is_process_stopped.await_count == 2
    stop_worker.launcher_process_manager.clear.assert_awaited_once()
    stop_worker.launcher_process_manager.kill.assert_not_awaited()
    auto_proxy.process.kill_process.assert_not_awaited()
    stop_worker.device.close.assert_awaited_once()


@pytest.mark.parametrize(
    ("complete", "cancelled", "polls"),
    [(True, False, 1), (False, False, 0), (True, True, 0)],
    ids=["timeout", "failed", "cancelled"],
)
async def test_stop_forces_launcher_exit(
    stop_worker, monkeypatch, complete, cancelled, polls
):
    monkeypatch.setattr(auto_proxy, "_GRACEFUL_EXIT_TIMEOUT_SECONDS", 0.01)
    stop_worker.run_complete = complete
    stop_worker.cancelled = cancelled
    stop_worker.script_config.run.close_on_manual_stop = True

    await stop_worker._stop_after_run()

    assert auto_proxy.process.is_process_stopped.await_count == polls
    stop_worker.launcher_process_manager.kill.assert_awaited_once()
    auto_proxy.process.kill_process.assert_awaited_once_with(
        stop_worker.launcher_exe_path
    )
    stop_worker.device.close.assert_awaited_once()


async def test_cancel_during_exit_wait_kills_then_reraises(stop_worker):
    auto_proxy.process.is_process_stopped.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await stop_worker._stop_after_run()

    stop_worker.launcher_process_manager.kill.assert_awaited_once()
    auto_proxy.process.kill_process.assert_awaited_once_with(
        stop_worker.launcher_exe_path
    )
    stop_worker.device.close.assert_awaited_once()


@pytest.mark.parametrize("stopped,started", [(True, True), (False, False)])
async def test_preserve_client_on_manual_stop_or_before_launch(
    stop_worker, stopped, started
):
    stop_worker.task_info.info.status = "cancelled" if stopped else "running"
    stop_worker.run_complete = False
    stop_worker._game_close_pending = started
    await stop_worker._stop_after_run()
    stop_worker.launcher_process_manager.kill.assert_awaited_once()
    stop_worker.device.close.assert_not_awaited()


async def test_close_failure_restores_slots_and_reports_error(stop_worker):
    stop_worker.run_complete = False
    stop_worker.log_monitor = None
    stop_worker._multi_ran = False
    stop_worker._log_nodes = None
    stop_worker._grouped = False
    stop_worker.cur_user_config = ZzzOdUserConfig()
    await stop_worker.cur_user_config.activate()
    stop_worker.cur_user_item = TaskUserItem()
    await stop_worker.cur_user_item.activate()
    await stop_worker.cur_user_item.set_state(status="异常")
    stop_worker._replay = auto_proxy.FailureReplay()
    stop_worker._replay_before_stop = Mock(return_value=nullcontext())
    stop_worker.device.close.side_effect = RuntimeError("无法关闭游戏")
    stop_worker._restore_injection = AsyncMock()
    with pytest.raises(RuntimeError, match="无法关闭游戏"):
        await stop_worker._finish_run()
    stop_worker._restore_injection.assert_awaited_once()
    assert stop_worker.cur_user_config.data.last_proxy_status == "失败"


async def test_game_window_matches_selected_executable(
    stop_worker, tmp_path, monkeypatch
):
    worker = stop_worker
    path = tmp_path / "ZenlessZoneZero.exe"
    worker.device.control = SimpleNamespace(
        config=SimpleNamespace(info=SimpleNamespace(path=path, wait_time=7))
    )
    worker.device.open = AsyncMock()
    worker._game_close_pending = False
    worker._push_dispatch_log = AsyncMock()
    wait = AsyncMock()
    monkeypatch.setattr(auto_proxy, "wait_process_window_ready", wait)
    await worker._open_game()
    worker.device.open.assert_awaited_once_with()
    wait.assert_awaited_once_with(
        auto_proxy.ProcessInfo(name=path.name, exe=str(path)), 7
    )
    await worker._close_game()
    await worker._close_game()
    worker.device.close.assert_awaited_once_with()


@pytest.mark.parametrize("log", ["", "开始加载实例配置 1001\n开始加载实例配置 9999"])
def test_replay_skips_unconfirmed_instance(log):
    worker = object.__new__(auto_proxy.ZzzOdAutoProxyWorker)
    worker._grouped = True
    worker._slot_users = {1001: (SimpleNamespace(status="异常"), None)}
    assert worker._replay_owner(log) is None
