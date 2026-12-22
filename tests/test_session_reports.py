"""验证分身无 Config.flush 初始化，以及主桌面/分身异常取消的报告收尾。"""

import asyncio
from unittest.mock import AsyncMock

import pytest
from app.config import ConfigCollection
from app.core import Config, Notify
from app.execution_session.remote_runner import RemoteL3Runner
from app.execution_session.rpc_bridge import Accounts
from app.models.config import PluginRecord
from app.models.task import TaskItem, TaskScriptItem, TaskUserItem

from zzzod_adapter.adapter import ZzzOdAdapter
from zzzod_adapter.config import ZzzOdConfig, ZzzOdUserConfig
from zzzod_adapter.expander import ZzzOdExpander


async def test_worker_enable_without_host_config_gateway(monkeypatch):
    monkeypatch.setattr("zzzod_adapter.adapter.is_worker", lambda: True)
    monkeypatch.setattr("zzzod_adapter.adapter.Config", object())
    record = PluginRecord.build(info={"plugin_name": "zzzod_adapter"})
    adapter = ZzzOdAdapter(record=record)
    await adapter.pre_enable()
    await adapter.on_disable()


@pytest.mark.parametrize("remote", [False, True])
@pytest.mark.parametrize("group", [False, True])
@pytest.mark.parametrize("status", ["异常", "已取消"])
@pytest.mark.parametrize("mode", ["逐条", "汇总", "关闭"])
async def test_report_before_snapshot(
    tmp_path, monkeypatch, remote, group, status, mode
):
    monkeypatch.chdir(tmp_path)
    scripts = ConfigCollection.build([ZzzOdConfig])
    await scripts.activate()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    sid = scripts.add(
        ZzzOdConfig,
        payload={
            "game_options": {"account_switch": "多实例切换" if group else "单实例切换"}
        },
    )
    await scripts.commit()
    script = scripts[sid]
    uid = script.users.add(ZzzOdUserConfig, payload={"notify": {"push_log_mode": mode}})
    finished = script.users.add(ZzzOdUserConfig)
    await script.users.commit()
    task = TaskItem()
    await task.activate()
    rid = task.scripts.add(TaskScriptItem, payload={"info": {"script_id": str(sid)}})
    await task.scripts.commit()
    run = task.scripts[rid]
    key = run.users.add(TaskUserItem, payload={"info": {"user_id": str(uid)}})
    prior = run.users.add(
        TaskUserItem, payload={"info": {"user_id": str(finished), "status": status}}
    )
    await run.users.commit()
    await run.users[prior].publish_log_analysis(nodes=(), close_reason="complete")
    user = run.users[key]
    ticket = await script.lock_x(cascade=False)
    expander = ZzzOdExpander(run, script)
    report = AsyncMock()
    monkeypatch.setattr(Notify, "push_proxy_result", report)
    try:
        if remote:
            runner = RemoteL3Runner(run, script)

            class BeforeSnapshot:
                requested = False

                async def call(self, method, **data):
                    if method in {"try_user", "try_group"}:
                        assert not self.requested
                        self.requested = True
                        if status == "已取消":
                            raise asyncio.CancelledError
                        failure = {"unsupported": "账号资源不可用"}
                        return {str(key): failure} if group else failure
                    return await runner.dispatch(method, data)

            accounts = Accounts(BeforeSnapshot(), ZzzOdUserConfig)
            expander.account_scope = accounts.open
            expander.account_group_scope = accounts.group
            await expander.prepare()
            if status == "已取消":
                with pytest.raises(asyncio.CancelledError):
                    await expander.dispatch_users((user,))
            else:
                await expander.dispatch_users((user,))
        else:
            await expander.prepare()
            await user.set_state(status=status)
        assert user.status == status
        await expander.finish()
        await expander.finish()
    finally:
        await script.unlock(ticket)
    assert user.status == status
    assert run.users[prior].log_analysis.close_reason == "complete"
    assert user.log_analysis.close_reason == "worker_error"
    report.assert_awaited_once()
    # 主桌面可直接读取账号日志模式；现有 dev6 分身未取得快照时无读取接口，
    # 不猜测模式以免在「关闭」设置下误补明细。
    expected_count = 0 if remote else int(mode != "关闭")
    assert report.await_args.kwargs["report"].result.count("⚠️ 节点采集不完整") == (
        expected_count
    )
    assert not script.users[uid].is_locked
