"""按一条龙的实例运行方式在已锁托管内展开账号。"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime
from uuid import UUID

from auto_mas_core import TaskMode, UserExpander
from auto_mas_core.devices.task import acquire_configured_device
from auto_mas_core.execution_session import SessionUnavailable
from auto_mas_core.host.core import GameManager
from auto_mas_core.host.core_notify_report import render_user_result_text
from auto_mas_core.host.models_notification_report import (
    TaskResultReport,
    UserReportText,
)
from auto_mas_core.host.models_schema import HistoryWrite
from auto_mas_core.host.models_task import SessionSummary, TaskUserItem
from auto_mas_core.host.utils import get_logger
from auto_mas_core.log_flow import LogFlowTaskReport, ReportMode
from auto_mas_core.services import wait_until_settled

from .auto_proxy import ZzzOdAutoProxyWorker
from .config import ZzzOdConfig, ZzzOdUserConfig
from .gui_session import ZzzOdConfigWorker, ZzzOdViewWorker
from .history import save_batch_history

logger = get_logger("ZZZ-OD 调度器")


class ZzzOdExpander(UserExpander[ZzzOdConfig]):
    """单账号由宿主逐个派发，注入多实例由一轮 worker 共同执行。"""

    log_report: LogFlowTaskReport | None = None

    async def prepare(self) -> None:
        self._started_at = datetime.now()
        self._shutdowns: list[Callable[[], Awaitable[None]]] = []
        self._report_modes: dict[UUID, ReportMode] = {}
        self.log_report = (
            LogFlowTaskReport(self.script_info)
            if self.task_info.mode == TaskMode.AUTO_PROXY
            else None
        )

    async def finish(self) -> None:
        log_report = self.log_report
        if log_report is None:
            return
        users = tuple(self.script_info.users.values())
        now = datetime.now()
        name = self.script_info.info.name
        try:
            for user in users:
                if (
                    user.status not in ("异常", "已取消")
                    or user.log_analysis.close_reason is not None
                    or user.log_analysis.nodes
                ):
                    continue
                mode = self._report_modes.get(user.uid)
                if mode is None and self.account_scope is None:
                    # 未进入执行的本地账号仍可由持有配置的宿主补记。
                    entry = self.resolve_user(user)
                    if isinstance(entry, ZzzOdUserConfig):
                        mode = entry.notify.push_log_mode
                elif mode is None and self.account_report_mode is not None:
                    # 未拿到快照时只按运行节点读取模式，不再申请账号租约。
                    try:
                        mode = await self.account_report_mode(user)
                    except SessionUnavailable as error:
                        logger.warning(f"读取账号报告模式失败：{error}")
                summary = SessionSummary(
                    reason="worker_error", nodes=(), detail="未能开始节点采集"
                )
                await user.record_log_analysis(summary)
                if mode is not None:
                    log_report.record(user, mode, summary)
            # 补记完成后按账号排版，避免重复使用终态摘要中已有的节点明细。
            result = render_user_result_text(
                UserReportText(
                    name=user.info.name or str(user.uid),
                    result=user.info.result,
                    detail_lines=tuple(log_report.details_for(user)),
                )
                for user in users
            )
            await log_report.send(
                title=f"{now:%m-%d} | {name}的自动代理任务报告",
                append_details=False,
                report=TaskResultReport.from_message(
                    {
                        "title": "自动代理任务报告",
                        "script_name": name,
                        "start_time": f"{self._started_at:%Y-%m-%d %H:%M:%S}",
                        "end_time": f"{now:%Y-%m-%d %H:%M:%S}",
                        "completed_count": sum(user.status == "完成" for user in users),
                        "uncompleted_count": sum(
                            user.status in ("异常", "等待", "已取消") for user in users
                        ),
                        "result": result or "用户未加载",
                    }
                ),
            )
        except Exception as error:
            logger.opt(exception=True).warning(f"推送代理结果失败：{error}")

    def _remember_report_mode(self, user: TaskUserItem, entry) -> None:
        # 只保留本轮报告所需的枚举，不让账号配置对象跨过租约。
        if self.log_report is not None and isinstance(entry, ZzzOdUserConfig):
            self._report_modes[user.uid] = entry.notify.push_log_mode

    @asynccontextmanager
    async def _snapshot_scope(self, scope, users):
        # 在取快照时取消没有 L4 负责结算。只标记这次申请且仍等待的节点。
        async with AsyncExitStack() as stack:
            try:
                entries = await stack.enter_async_context(scope)
            except asyncio.CancelledError:
                for user in users:
                    if user.status == "等待":
                        await user.set_state(status="已取消")
                raise
            yield entries

    async def _dispatch_individual_users(self, users: tuple[TaskUserItem, ...]) -> None:
        scope = self.account_scope
        if scope is None or self.group_entries or self.log_report is None:
            await super().dispatch_users(users)
            return

        @asynccontextmanager
        async def remember_mode(user: TaskUserItem):
            async with self._snapshot_scope(scope(user), (user,)) as entry:
                self._remember_report_mode(user, entry)
                yield entry

        # L3 取得账号后、准备设备前读取；即使未构造 worker 也能补记。
        self.account_scope = remember_mode
        try:
            await super().dispatch_users(users)
        finally:
            self.account_scope = scope

    def can_run_user(self, entry):
        admitted = super().can_run_user(entry) and (
            self.task_info.mode != TaskMode.AUTO_PROXY or entry.info.remained_day != 0
        )
        if admitted and isinstance(entry, ZzzOdUserConfig) and entry.is_locked:
            # L3 检查已锁账号的准入后才准备设备，设备失败可能没有 worker。
            index = self.script_info.current.index
            user = self.script_info.users.get(index) if index is not None else None
            if user is not None and user.info.user_id == str(entry.uid):
                self._remember_report_mode(user, entry)
        return admitted

    def build_worker(self, user, config, *, device=None):
        match self.task_info.mode:
            case TaskMode.SCRIPT_CONFIG:
                return ZzzOdConfigWorker(self, user, config, device=device)
            case TaskMode.SCRIPT_VIEW:
                return ZzzOdViewWorker(self, user, config, device=device)
            case TaskMode.AUTO_PROXY:
                self._remember_report_mode(user, config)
                defer_shutdown = (
                    self._shutdowns.append
                    if self.script_config.game_options.account_switch == "多实例切换"
                    else None
                )
                return ZzzOdAutoProxyWorker(
                    self, user, config, device=device, defer_shutdown=defer_shutdown
                )
            case _:
                raise ValueError("一条龙不支持当前执行模式")

    async def dispatch_users(self, users: tuple[TaskUserItem, ...]) -> None:
        if (
            self.task_info.mode != TaskMode.AUTO_PROXY
            or self.script_config.game_options.account_switch != "多实例切换"
        ):
            await self._dispatch_individual_users(users)
            return

        if self.account_group_scope is None:
            await self._dispatch_instances(users)
            return
        async with self._snapshot_scope(
            self.account_group_scope(users), users
        ) as entries:
            self.group_entries = entries
            try:
                leased = tuple(user for user in users if user.info.user_id in entries)
                for user in leased:
                    self._remember_report_mode(user, entries[user.info.user_id])
                await self._dispatch_instances(leased)
            finally:
                self.group_entries = {}

    async def _dispatch_instances(self, users: tuple[TaskUserItem, ...]) -> None:
        inject = []
        direct = []
        for user in users:
            entry = self.resolve_user(user)
            if isinstance(entry, ZzzOdUserConfig) and entry.info.mode != "native":
                inject.append(user)
            else:
                direct.append(user)

        if inject:
            await self._run_group(tuple(inject))
        await self._dispatch_individual_users(tuple(direct))
        if self._shutdowns and all(user.status in ("完成", "跳过") for user in users):
            await self._shutdowns[0]()

    @asynccontextmanager
    async def _lock_accounts(self, users):
        remaining = dict.fromkeys(user.info.user_id for user in users)
        if len(remaining) != len(users) or "default" in remaining:
            raise ValueError("一条龙多实例运行需要不同的真实账号")
        last_message = None
        while True:
            if self.task_info.info.status == "cancelled":
                raise asyncio.CancelledError
            async with AsyncExitStack() as locks:
                locked = []
                for user in users:
                    if user.info.user_id not in remaining:
                        continue
                    entry = self.resolve_user(user)
                    if entry is None:
                        remaining.pop(user.info.user_id)
                        await self.record_user_state(
                            user, status="异常", reason="账号配置已删除或替换"
                        )
                        continue
                    ticket = await entry.try_lock_x(cascade=True)
                    if ticket is None:
                        waiting = user
                        break
                    locks.push_async_callback(entry.unlock, ticket)
                    if self.resolve_user(user) is not entry:
                        remaining.pop(user.info.user_id)
                        await self.record_user_state(
                            user, status="异常", reason="账号配置已删除或替换"
                        )
                    elif not self.can_run_user(entry):
                        remaining.pop(user.info.user_id)
                        await self.record_user_state(
                            user, status="跳过", reason="账号已禁用或剩余天数不足"
                        )
                    else:
                        self._remember_report_mode(user, entry)
                        locked.append((user, entry))
                else:
                    yield tuple(locked)
                    return
            message = f"等待一条龙批次账号「{waiting.info.name}」释放配置锁。"
            if message != last_message:
                await self.script_info.append_log(message + "\n")
                last_message = message
            await asyncio.sleep(1)

    def _binding(self, entry: ZzzOdUserConfig):
        return (
            self.script_config.game if entry.game.game_id == "@parent" else entry.game
        )

    @asynccontextmanager
    async def _batch_game_scope(self, user, entry):
        if (
            self.account_game_scope is not None
            and self.script_config.game_options.enabled
            and entry.game.game_id != "@parent"
        ):
            async with self.account_game_scope(user):
                yield
        else:
            yield

    async def _run_group(self, users: tuple[TaskUserItem, ...]) -> None:
        async with self._lock_accounts(users) as locked:
            self.report_account_admission(bool(locked))
            groups = {}
            # 分身拿到的独立绑定可能尚未挂载。先逐号解析目标，避免跨设备持票等待。
            for user, entry in locked:
                try:
                    async with self._batch_game_scope(user, entry):
                        binding = self._binding(entry)
                        reason = (
                            entry.game.unavailable_reason or binding.unavailable_reason
                        )
                        target = (
                            entry.game.game_id == "@parent",
                            binding.game_id,
                            binding.device_id,
                        )
                except SessionUnavailable as error:
                    # 设备申请失败由宿主写入历史，不再用失效租约补记。
                    await self.record_user_state(user, status="异常", reason=str(error))
                    continue
                if reason:
                    await self.record_user_state(user, status="异常", reason=reason)
                else:
                    groups.setdefault(target, []).append((user, entry))
            for participants in groups.values():
                lead, config = participants[0]
                async with AsyncExitStack() as scope:
                    try:
                        await scope.enter_async_context(
                            self._batch_game_scope(lead, config)
                        )
                    except SessionUnavailable as error:
                        for user, _ in participants:
                            await self.record_user_state(
                                user, status="异常", reason=str(error)
                            )
                        continue
                    await self._run_bound_group(participants)

    async def _run_bound_group(
        self,
        participants: list[tuple[TaskUserItem, ZzzOdUserConfig]],
    ) -> None:
        """完成同一设备的整轮执行和收尾后，再交给下一组。"""
        lead, config = participants[0]
        self.script_info.current.index = lead.uid
        await self.script_info.commit()
        runs = tuple(user for user, _ in participants)
        ticket = None
        prepared = False
        try:
            if config.game.game_id == "@parent":
                device = self.device
            else:
                ticket, device = await acquire_configured_device(
                    config,
                    subscriber_id=self.task_info.uid,
                    usage=f"{self.script_info.info.name} / {lead.info.name}",
                )
            prepared = True
            await self.spawn(
                ZzzOdAutoProxyWorker(
                    self,
                    lead,
                    config,
                    device=device,
                    participants=runs,
                    defer_shutdown=self._shutdowns.append,
                )
            )
        except asyncio.CancelledError:
            for user in runs:
                if user.status in ("等待", "运行"):
                    await user.set_state(status="已取消")
            raise
        except Exception as error:
            for user in runs:
                if user.status in ("等待", "运行"):
                    await self.record_user_state(user, status="异常", reason=str(error))
                    if not prepared:
                        await save_batch_history(
                            self,
                            user,
                            [
                                HistoryWrite(
                                    time=datetime.now().astimezone(),
                                    username=user.info.name,
                                    script_name=self.script_info.info.name,
                                    status="error",
                                    message=f"账号游戏资源准备失败，未进入一条龙批次：{error}",
                                    logs=self.script_info.current.log + str(error),
                                )
                            ],
                        )
        finally:
            if ticket is not None:
                await wait_until_settled(
                    asyncio.create_task(GameManager.unsubscribe(ticket))
                )

        for user in runs:
            if user.status in ("等待", "运行"):
                await self.record_user_state(
                    user, status="异常", reason="一条龙成组运行未返回账号结果"
                )
