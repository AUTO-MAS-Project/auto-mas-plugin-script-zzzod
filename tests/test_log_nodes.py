"""以 LogFlow 子进程捕获的节点核对一条龙账号归属和旧报告语义。"""

import asyncio
from datetime import datetime, timedelta

import pytest
from auto_mas_core.log_flow import FileInput, LogMonitor, NodeAttribute, analyze_logs

from zzzod_adapter.auto_proxy import _LogCursor
from zzzod_adapter.log_nodes import DECLARATION, ZzzOdNodes


async def _capture_nodes(path, lines):
    path.touch()
    source = await FileInput(path=str(path)).capture_start()
    async with analyze_logs(DECLARATION, file=source) as flow:
        with path.open("a", encoding="utf-8") as stream:
            stream.write(lines)
    assert flow.result is not None and flow.result.complete
    return flow.result.nodes


async def test_monthly_days_single_slot_and_retry_preview(tmp_path):
    path = tmp_path / "one-dragon.log"
    started = datetime(2026, 12, 1, 8)
    nodes = ZzzOdNodes(())
    first = await _capture_nodes(
        path,
        "[08:01:15.123] [app.py 314] [INFO]: 资产记录：月卡剩余 18 天\n"
        "资产记录：月卡剩余天数识别失败\n"
        "活动记录：月卡剩余 30 天\n",
    )
    assert len(first) == 1
    nodes.record_attempt(first, (101,), started_at=started)
    (original,) = nodes.for_account({101: ""})
    assert original.node_type == "月卡剩余天数"
    assert original.status == "info"
    assert original.text == "📅 月卡剩余: 18 天"
    event = started.replace(minute=1, second=15, microsecond=123000)
    assert original.timestamp == event.timestamp()
    assert original.revision == 1

    retry = await _capture_nodes(path, "资产记录：月卡剩余 0 天\n")
    preview = nodes.preview_attempt(retry, (101,), started_at=started)
    (updated,) = preview.for_account({101: ""})
    assert updated.node_id == original.node_id == "zzzod/101/monthly_days"
    assert updated.revision == 2
    assert updated.text == "📅 月卡剩余: 0 天"
    assert updated.attributes == (NodeAttribute(key="monthly_days", value=0),)
    assert nodes.for_account({101: ""}) == (original,)
    nodes.record_attempt(retry, (101,), started_at=started)
    assert nodes.for_account({101: ""}) == (updated,)


async def test_monthly_days_stay_with_selected_slots_in_preview(tmp_path):
    started = datetime(2026, 12, 1, 8)
    nodes = ZzzOdNodes(())
    captured = await _capture_nodes(
        tmp_path / "one-dragon.log",
        "资产记录：月卡剩余 9 天\n"
        "开始加载实例配置 101\n资产记录：月卡剩余 18 天\n"
        "开始加载实例配置 102\n资产记录：月卡剩余 3 天\n"
        "开始加载实例配置 999\n资产记录：月卡剩余 22 天\n",
    )
    nodes.record_attempt(captured, (101, 102), started_at=started)
    preview = nodes.preview_attempt((), (101, 102), started_at=started)
    result = preview.for_account({101: "A", 102: "B"})
    assert [(n.node_id, n.revision, n.text) for n in result] == [
        ("zzzod/101/monthly_days", 1, "【A】📅 月卡剩余: 18 天"),
        ("zzzod/102/monthly_days", 1, "【B】📅 月卡剩余: 3 天"),
    ]
    assert nodes.for_account({999: ""}) == ()


@pytest.mark.parametrize("replacement", ("append", "rotate", "truncate"))
async def test_shared_file_monitor_drains_nodes_without_replaying_old_log(
    tmp_path, replacement
):
    path = tmp_path / "one-dragon.log"
    started = datetime.now().astimezone().replace(hour=12, minute=0, second=0)
    current = started + timedelta(seconds=1)
    seen = []
    ready = asyncio.Event()

    async def business_callback(lines, _time):
        seen.extend(lines)
        ready.set()

    monitor = LogMonitor((1, 13), "%H:%M:%S.%f", business_callback)
    # 上游行只有钟点，之前那轮若是昨天夜里，单靠钟点过滤会误收这条。
    path.write_text("[23:59:00.000] 指令[ 领取奖励 ] 执行失败\n", encoding="utf-8")
    cursor = _LogCursor.capture(path)
    assert cursor is not None
    async with analyze_logs(DECLARATION, monitor=monitor) as analysis:
        if replacement == "rotate":
            path.rename(path.with_suffix(".old"))
        elif replacement == "truncate":
            path.write_text("", encoding="utf-8")
        with path.open("a", encoding="utf-8") as stream:
            stream.write(
                f"[{current:%H:%M:%S}.001] 开始加载实例配置 101\n"
                f"[{current:%H:%M:%S}.002] 指令[ 领取奖励 ] 执行成功\n"
            )
        await monitor.start_monitor_file(lambda: path, started, cursor.offset_for(path))
        try:
            async with asyncio.timeout(5):
                await ready.wait()
            with path.open("a", encoding="utf-8") as stream:
                stream.write(f"[{current:%H:%M:%S}.003] 应用已完成 日常\n")
        finally:
            await monitor.stop()
    assert analysis.result is not None and analysis.result.complete
    nodes = ZzzOdNodes({"领取奖励", "日常"})
    nodes.record_attempt(analysis.result.nodes, (101,), started_at=started)
    assert [(node.status, node.text) for node in nodes.for_account({101: ""})] == [
        ("success", "领取奖励"),
        ("skipped", "日常"),
    ]
    assert "执行失败" not in "".join(seen)


async def test_logflow_attempts_keep_slot_ownership_and_real_terminal_results(tmp_path):
    path = tmp_path / "one-dragon.log"
    path.write_text(
        "开始加载实例配置 101\n指令[ 领取奖励 ] 执行失败\n", encoding="utf-8"
    )
    source = await FileInput(path=str(path)).capture_start()
    nodes = ZzzOdNodes({"体力刷本", "领取奖励", "通知"})
    started = datetime(2026, 12, 1, 8)

    async with analyze_logs(DECLARATION, file=source) as flow:
        with path.open("a", encoding="utf-8") as stream:
            stream.write(
                "开始加载实例配置 101\n"
                "指令[ 进入战斗 ] 执行失败 返回状态 驱动盘数量已达到可拥有上限\n"
                "[08:01:12.000] 指令[ 体力刷本 ] 执行成功 返回状态 剩余电量 60\n"
                "指令[ 通知 ] 执行失败 返回状态 有任务失败\n"
                "开始加载实例配置 102\n"
                "指令[ 领取奖励 ] 执行失败 返回状态 未找到奖励\n"
                "开始加载实例配置 999\n"
                "指令[ 领取奖励 ] 执行成功\n"
            )
    assert flow.result is not None and flow.result.complete
    nodes.record_attempt(flow.result.nodes, (101, 102), started_at=started)
    old_second = nodes.for_account({101: "A", 102: "B"})[-1]

    retry = await FileInput(path=str(path)).capture_start()
    async with analyze_logs(DECLARATION, file=retry) as flow:
        with path.open("a", encoding="utf-8") as stream:
            stream.write(
                "开始加载实例配置 101\n"
                "应用已完成 体力刷本\n"
                "开始加载实例配置 102\n"
                "应用已完成 领取奖励\n"
            )
    assert flow.result is not None and flow.result.complete
    nodes.record_attempt(flow.result.nodes, (101, 102), started_at=started)

    first = nodes.for_account({101: ""})
    second = nodes.for_account({102: ""})
    assert [(node.status, node.text) for node in first] == [
        ("success", "体力刷本"),
        ("exception", "体力刷本（驱动盘数量已达到可拥有上限）"),
        ("info", "🔋 剩余体力: 60"),
    ]
    assert first[0].timestamp == started.replace(minute=1, second=12).timestamp()
    assert [(node.status, node.text) for node in second] == [
        ("failed", "领取奖励（未找到奖励）")
    ]
    assert second[0].node_id == old_second.node_id
    assert second[0].revision == old_second.revision

    retry = await FileInput(path=str(path)).capture_start()
    async with analyze_logs(DECLARATION, file=retry) as flow:
        with path.open("a", encoding="utf-8") as stream:
            stream.write(
                "开始加载实例配置 101\n"
                "指令[ 领取奖励 ] 执行成功\n"
                "开始加载实例配置 102\n"
                "指令[ 领取奖励 ] 执行成功\n"
            )
    assert flow.result is not None and flow.result.complete
    preview = nodes.preview_attempt(flow.result.nodes, (101, 102), started_at=started)
    new_second = preview.for_account({101: "A", 102: "B"})[-1]
    assert new_second.sequence != old_second.sequence
    assert new_second.node_id == old_second.node_id
    assert new_second.revision == old_second.revision + 1
