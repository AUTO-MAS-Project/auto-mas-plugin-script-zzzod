#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team
#
#   This file is part of AUTO-MAS.
#
#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License
#   as published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.
#
#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
#   GNU Affero General Public License for more details.
#
#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.

"""使用宿主 worker 生命周期运行一条龙原生 GUI 会话。"""

import asyncio
import json
from contextlib import ExitStack

from auto_mas_core import Config, ModeWorker, TaskMode
from auto_mas_core.host.services import script_install
from auto_mas_core.host.utils import ProcessInfo, ProcessManager, get_logger

from .config import ZzzOdUserConfig
from .launchers import find_launcher_exe
from .slots import collect_used_slot_idxs, ensure_user_slot, prepare_occupied_slots
from .tools import (
    archive_mas_config_backup,
    archive_onedragon_backup,
    collect_mas_user_info,
    find_active_instance,
    instance_dir,
    launch_args_patch,
    normalize_app_group_entries,
    read_after_done,
    read_app_group,
    read_game,
    read_game_account,
    restore_instance_view,
    set_active_instance,
    split_dx12_argument,
    user_field_patch,
    write_app_group,
    write_game,
    write_game_account,
    write_instance_view,
)

logger = get_logger("ZZZ-OD 脚本设置")


class _GuiSession(ModeWorker):
    """共享打开和恢复逻辑，专用 worker 声明不同的公开调度模式。"""

    def __init__(self, expander, user, config, *, device=None):
        super().__init__(expander, user, config, device=device)
        self.cur_user_config = config
        self.view_only = self.mode == TaskMode.SCRIPT_VIEW
        self._session_slot = None
        self._original_active_idx: int | None = None
        self._session_native_idx: int | None = None
        self._changed_native_active = False
        self._installation = ExitStack()
        self._has_installation = False
        self._launched = False
        self.process_manager = ProcessManager()

    async def check(self) -> str | None:
        if self.cur_user_config is not None and not isinstance(
            self.cur_user_config, ZzzOdUserConfig
        ):
            return "绝区零一条龙账号配置类型错误"
        root = self.expander.script_config.info.root_path
        if root is None:
            return "请先配置绝区零一条龙安装目录"
        self.root_path = root.resolve()
        self.exe_path = find_launcher_exe(self.root_path)
        # 宿主从账号页打开配置会话时，原生来源沿用完整原生实例列表。
        if self.cur_user_config is None or (
            not self.view_only and self.cur_user_config.info.mode == "native"
        ):
            self.cur_user_config = None
            idx = self.expander.context.params.get("instance_idx")
            if idx is not None and (type(idx) is not int or idx < 0):
                return "instance_idx 必须为非负整数"
            self._session_native_idx = idx
        return None

    async def prepare(self) -> None:
        self._installation.enter_context(
            script_install.installation_access(self.root_path)
        )
        self._has_installation = True

    async def main_logic(self) -> None:
        # 用户会话：合成注册表视图（仅本槽，active=本槽）+ 以 MAS 字段为基线
        # 注入绑定槽（GUI 所见即本页配置，不清运行记录）；关闭时回读 GUI 改动。
        # 查看会话（view_only）跳过基线注入——槽里是刚恢复的历史备份，所见即备份；
        # 也跳过 MAS 槽归档（恢复动作自身已归档恢复前内容）
        if self.cur_user_config is not None:

            def prepare_session(cancelled) -> set[int]:
                restore_instance_view(self.root_path)
                if cancelled.is_set():
                    return set()
                # 回收和合成视图写入之前，归档未被本次会话触碰的原生配置。
                try:
                    archive_onedragon_backup(self.root_path)
                except Exception as e:
                    logger.opt(exception=True).warning(
                        f"归档 zzz-od 原生配置快照失败: {e}"
                    )
                if cancelled.is_set():
                    return set()
                excluded = {self.cur_user_config.uid}
                # 查看历史备份时只查占用，不回收目录。
                if self.view_only:
                    return collect_used_slot_idxs(
                        self.root_path,
                        scripts=Config.ScriptConfig,
                        exclude_uids=excluded,
                    )
                return prepare_occupied_slots(
                    self.root_path,
                    scripts=Config.ScriptConfig,
                    script_id=self.script_info.script_id,
                    exclude_uids=excluded,
                )

            used = await script_install.run_worker(prepare_session)
            slot = await ensure_user_slot(
                self.root_path,
                self.cur_user_config,
                used,
                script_id=self.script_info.script_id,
                owner_uid=str(self.cur_user_config.uid),
            )
            self._session_slot = slot
            write_instance_view(
                self.root_path,
                [(slot, f"MAS-{self.cur_user_config.info.name}")],
                active_idx=slot,
                after_done=None
                if self.view_only
                else str(self.cur_user_config.one_dragon.after_done or "关闭游戏"),
            )
            if self.view_only:
                logger.info(
                    f"启动 zzz-od 原生查看: {self.exe_path} (用户绑定槽 {slot:02d}, "
                    f"只读预览，不注入不回读)"
                )
            else:
                # MAS 账号槽快照（含配队等全部内容），供配置恢复——统一入口
                # 会先物化本页账号+编排进槽（它们只存在 UserData，槽要会话
                # 注入才带上；直接快照会漏掉，恢复会把本页字段清空）
                if instance_dir(self.root_path, slot).is_dir():
                    archive_mas_config_backup(
                        self.script_info.script_id,
                        slot,
                        instance_dir(self.root_path, slot),
                        self.cur_user_config,
                        meta=collect_mas_user_info(self.cur_user_config),
                    )
                cfg = self.cur_user_config
                apps = json.loads(cfg.one_dragon.app_list or "[]")
                if not isinstance(apps, list):
                    raise ValueError("一条龙任务编排数据异常, 请重新编辑任务配置")
                directory = instance_dir(self.root_path, slot)
                write_game_account(directory, user_field_patch(cfg))
                write_game(directory, launch_args_patch(cfg))
                write_app_group(directory, normalize_app_group_entries(apps))
                logger.info(
                    f"启动 zzz-od 原生设置: {self.exe_path} (用户绑定槽 {slot:02d}, "
                    f"以 MAS 配置为基线)"
                )
        else:
            # 托管级会话（直控「在一条龙内配置」入口）：先自愈崩溃残留的
            # 合成视图，保证拉起的是完整原生实例列表，不做隔离与注入。
            # 指定了会话实例时把原生活跃临时切过去（GUI 打开即正在编辑的
            # 实例），原活跃在会话结束还原
            restore_instance_view(self.root_path)
            if self._session_native_idx is not None:
                active = find_active_instance(self.root_path)
                self._original_active_idx = (
                    int(active["idx"]) if active is not None else None
                )
                if self._original_active_idx != self._session_native_idx:
                    set_active_instance(self.root_path, self._session_native_idx)
                    self._changed_native_active = True
            logger.info(f"启动 zzz-od 原生设置: {self.exe_path}")
        # 无参数启动 = GUI 模式；启动器要求管理员权限，elevated 避免二次 UAC
        await self.process_manager.open_process(
            self.exe_path,
            target_process=ProcessInfo(
                name=self.exe_path.name,
                exe=str(self.exe_path),
                cmdline=None,
            ),
            elevated=True,
        )
        self._launched = True
        await asyncio.Future()

    async def _readback_user_fields(self, slot: int) -> None:
        """把 GUI 会话落盘的账号字段、启动参数与任务编排回读到 MAS 账号字段。

        - 区服/路径/语言/B服名：无条件回读（客观字段，槽值即真相）；
        - 账号/密码：槽值非空才回读（留空=沿用登录态语义，避免清空被读回）；
        - 启动参数：无条件回读，-use-d3d12 拆到 Dx12 开关（勾选框为唯一权威）；
        - 任务编排：取 ``_group.yml`` 全量条目顺序（含未启用项）整表进 AppList
          （运行侧 parse_user_apps 只消费启用项，未启用项原位保留顺序）。
        """

        cfg = self.cur_user_config
        if cfg is None:
            return
        slot_dir = instance_dir(self.root_path, slot)
        account = read_game_account(slot_dir)
        account_fields = type(cfg.game_options).model_validate(
            {
                "game_region": str(account.get("game_region") or "cn"),
                "game_path": str(account.get("game_path") or ""),
                "game_language": str(account.get("game_language") or "cn"),
                "bilibili_account_name": str(
                    account.get("bilibili_account_name") or ""
                ),
            }
        )
        cfg.game_options.game_region = account_fields.game_region
        cfg.game_options.game_path = account_fields.game_path
        cfg.game_options.game_language = account_fields.game_language
        cfg.game_options.bilibili_account_name = account_fields.bilibili_account_name
        await cfg.commit()
        if str(account.get("account") or "").strip():
            cfg.info.id = str(account.get("account"))
            await cfg.commit()
        if str(account.get("password") or "").strip():
            cfg.info.password = str(account.get("password"))
            await cfg.commit()
        # 启动参数：客观字段无条件回读（GUI 内改了 -use-d3d12 等也要同步回
        # MAS 字段，否则下次注入会被本页旧值覆盖）；缺失键合并上游默认值；
        # -use-d3d12 拆到 Dx12 开关，高级参数只存其余部分（勾选框为唯一权威）
        game_cfg = read_game(slot_dir)
        cfg.game_options.launch_argument = bool(game_cfg.get("launch_argument", False))
        await cfg.commit()
        launch_fields = type(cfg.game_options).model_validate(
            {
                "screen_size": str(game_cfg.get("screen_size") or "1920x1080"),
                "full_screen": str(game_cfg.get("full_screen") or "0"),
                "monitor": str(game_cfg.get("monitor") or "1"),
            }
        )
        cfg.game_options.screen_size = launch_fields.screen_size
        cfg.game_options.full_screen = launch_fields.full_screen
        cfg.game_options.popup_window = bool(game_cfg.get("popup_window", False))
        has_dx12, advance_rest = split_dx12_argument(
            str(game_cfg.get("launch_argument_advance") or "")
        )
        cfg.game_options.dx12 = has_dx12
        cfg.game_options.launch_argument_advance = advance_rest
        cfg.game_options.monitor = launch_fields.monitor
        await cfg.commit()
        all_apps = normalize_app_group_entries(read_app_group(slot_dir))
        cfg.one_dragon.app_list = json.dumps(all_apps, ensure_ascii=False)
        await cfg.commit()
        # 「结束后」：视图由会话注入该键，GUI 所见即可回读；必须在
        # restore_instance_view 还原前执行（本函数由 final_task 在还原前调用）
        cfg.one_dragon.after_done = (
            type(cfg.one_dragon)
            .model_validate({"after_done": read_after_done(self.root_path)})
            .after_done
        )
        await cfg.commit()
        logger.info(
            f"绑定槽 {slot:02d} 会话改动已回读账号配置 (任务 {len(all_apps)} 项)"
        )

    def _restore_native_active(self) -> None:
        """会话结束还原会话前的原生活跃实例（仅做过临时切换时）。"""

        if self._changed_native_active:
            set_active_instance(self.root_path, self._original_active_idx)
            self._changed_native_active = False

    async def finish(self) -> None:
        if not self._has_installation:
            return
        try:
            try:
                if (
                    self._launched
                    and self._session_slot is not None
                    and not self.view_only
                ):
                    await self._readback_user_fields(self._session_slot)
            finally:
                try:
                    await self.process_manager.kill()
                finally:
                    try:
                        restore_instance_view(self.root_path)
                    finally:
                        self._restore_native_active()
        finally:
            self._installation.close()
            self._has_installation = False


class ZzzOdConfigWorker(_GuiSession):
    """原生 GUI 配置会话。"""

    mode = TaskMode.SCRIPT_CONFIG


class ZzzOdViewWorker(_GuiSession):
    """原生 GUI 查看会话，关闭时跳过写回。"""

    mode = TaskMode.SCRIPT_VIEW
