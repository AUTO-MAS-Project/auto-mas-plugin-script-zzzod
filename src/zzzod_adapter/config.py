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

"""绝区零一条龙托管和账号配置，接手内置专项的旧配置。"""

import json
from copy import deepcopy
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal

from auto_mas_core import (
    Plugin,
    ScriptEntry,
    TagItem,
    UserEntry,
    ui_visibility,
)
from auto_mas_core.host.config import (
    ConfigCollection,
    ConfigGroup,
    FieldChangeEvent,
    UiVisibility,
    Virtual,
    collection,
    encrypted,
    legacy,
    tz,
    ui,
    virtual_field,
)
from auto_mas_core.host.config_types import (
    CliArgumentString,
    FilePath,
    FolderPath,
    WindowsNameString,
)
from auto_mas_core.host.models_config_queue import Webhook
from auto_mas_core.host.models_config_shared import (
    none_as,
)
from auto_mas_core.host.utils import UTC4
from auto_mas_core.host.utils import constants as _utils_constants
from pydantic import Field, model_validator

from .client_binding import AccountClientBinding, ClientBinding


# 专项自行生成账号标签，不依赖宿主私有展示函数。
def _tag_last_status(status: object) -> str:
    """「上次」标签文案。存储值的默认是「未知」，但从没跑过的用户显示「未知」很怪，
    页面上写成「未运行」；其余状态（成功 / 失败 / 运行中）原样。"""

    text = str(status or "").strip()
    return "未运行" if text in ("", "未知") else text


if TYPE_CHECKING:
    from auto_mas_core.host.utils_common_config import restore as restore_sdk


class ZzzOdUserConfig(UserEntry):
    game: Annotated[
        AccountClientBinding, ui(visibility=lambda entry: entry._game_visibility())
    ] = Field(default_factory=AccountClientBinding)

    def _game_visibility(self) -> UiVisibility:
        script = self.parent.parent if self.parent is not None else None
        return (
            UiVisibility.SHOW
            if script is not None and script.game_options.enabled
            else UiVisibility.HIDE
        )

    """绝区零一条龙账号配置（zzz-od 线，MaaEnd 式字段化账号配置）

    账号配置的事实源是本类的 配置字段（web 界面直接编辑，走通用
    updateUser 链路）：Game 区为账号/区服/游戏路径，OneDragon 区为一条龙
    任务编排（JSON，顺序即执行顺序）。运行时由这些字段生成 game_account.yml
    与 one_dragon/_group.yml 注入当前活跃实例槽、结束恢复原状（MAS 不留
    痕迹）。原生（native）来源不使用字段配置，直接以 zzz-od 原生配置运行。
    """

    class DataFields(ConfigGroup):
        last_proxy_date: Annotated[
            datetime,
            tz(UTC4),
            ui(format="date"),
            legacy(group="Data", name="LastProxyDate"),
        ] = Field(
            default_factory=lambda: datetime(2000, 1, 1, tzinfo=UTC4),
            description="上次代理日期",
        )
        proxy_times: Annotated[
            int, Field(ge=0, le=9999), legacy(group="Data", name="ProxyTimes")
        ] = Field(default=0, description="代理次数")
        last_proxy_status: Annotated[
            Literal["未知", "成功", "失败", "维护中", "运行中"],
            legacy(group="Data", name="LastProxyStatus"),
        ] = Field(default="未知", description="上次代理状态")
        launcher_last_good: Annotated[
            Literal["", "原始", "集成"],
            ui(visibility=UiVisibility.HIDE),
            legacy(group="Data", name="LauncherLastGood"),
        ] = Field(
            default_factory=lambda: "",
            description='智能启动器模式最近一次成功运行的启动器（""=尚未记录；下次智能优先用它）',
        )

    data: DataFields = Field(default_factory=DataFields)

    class GameFields(ConfigGroup):
        bilibili_account_name: Annotated[
            str, legacy(group="Game", name="BilibiliAccountName")
        ] = Field(default_factory=lambda: "", description="B服登录账号名")

        custom_win_title: Annotated[
            str, legacy(group="Game", name="CustomWinTitle")
        ] = Field(default_factory=lambda: "", description="自定义窗口标题")

        dx12: Annotated[bool, legacy(group="Game", name="Dx12")] = Field(
            default_factory=lambda: False,
            description="DX12 启动（MAS 便捷开关：注入时把 -use-d3d12 合并进一条龙的 launch_argument_advance；上游无独立字段，勾选框是唯一权威）",
        )

        full_screen: Annotated[
            Literal["0", "1"], legacy(group="Game", name="FullScreen")
        ] = Field(
            default_factory=lambda: "0",
            description="全屏模式（上游枚举原值为字符串：'0'=窗口化 '1'=全屏）",
        )

        game_language: Annotated[
            Literal["cn", "en"], legacy(group="Game", name="GameLanguage")
        ] = Field(default_factory=lambda: "cn", description="游戏界面语言")

        game_path: Annotated[FilePath, legacy(group="Game", name="GamePath")] = Field(
            default_factory=lambda: None,
            description="游戏 exe 完整路径（ZenlessZoneZero.exe）",
        )

        game_region: Annotated[
            Literal["cn", "cn_b", "us", "eu", "asia", "twhkmo"],
            legacy(group="Game", name="GameRegion"),
        ] = Field(
            default_factory=lambda: "cn",
            description="游戏区服（zzz-od game_account.yml 的 game_region 取值）",
        )

        launch_argument: Annotated[
            bool, legacy(group="Game", name="LaunchArgument")
        ] = Field(
            default_factory=lambda: False,
            description="一条龙游戏启动参数（game.yml 六字段，照抄上游 BasicGameConfig 默认值与取值；一条龙启动游戏时消费，总开关关闭则全部不生效）： 启动参数总开关",
        )

        launch_argument_advance: Annotated[
            str, legacy(group="Game", name="LaunchArgumentAdvance")
        ] = Field(
            default_factory=lambda: "",
            description="高级参数（原样透传给一条龙拼接，上游不解析，不做 shlex 校验）",
        )

        monitor: Annotated[
            Literal["1", "2", "3", "4"], legacy(group="Game", name="Monitor")
        ] = Field(
            default_factory=lambda: "1",
            description="显示器序号（上游枚举原值为字符串）",
        )

        platform: Annotated[Literal["PC"], legacy(group="Game", name="Platform")] = (
            Field(
                default_factory=lambda: "PC",
                description="游戏平台（上游枚举 GamePlatformEnum.PC 的真实值为大写 'PC'）",
            )
        )

        popup_window: Annotated[bool, legacy(group="Game", name="PopupWindow")] = Field(
            default_factory=lambda: False,
            description="无边框窗口（一条龙拼参时转 -popupwindow）",
        )

        screen_size: Annotated[
            Literal["1920x1080", "2560x1440", "3840x2160"],
            legacy(group="Game", name="ScreenSize"),
        ] = Field(
            default_factory=lambda: "1920x1080", description="窗口尺寸（上游枚举原值）"
        )

        use_custom_win_title: Annotated[
            bool, legacy(group="Game", name="UseCustomWinTitle")
        ] = Field(default_factory=lambda: False, description="是否使用自定义窗口标题")

    game_options: GameFields = Field(default_factory=GameFields)

    @model_validator(mode="before")
    @classmethod
    def _prepare_input(cls, value):
        """旧版同时保存了基类默认值和专项设置，读取专项实际使用的值。"""
        if isinstance(value, dict) and ("Info" in value or "Notify" in value):
            value = dict(value)
            if isinstance(value.get("Info"), dict) and isinstance(
                value.get("info"), dict
            ):
                metadata = dict(value["info"])
                for old, current in (
                    ("Base", "mode"),
                    ("Mode", "mode"),
                    ("IfQuickConfig", "if_quick_config"),
                ):
                    if old in value["Info"]:
                        metadata.pop(current, None)
                value["info"] = metadata
            if "Notify" in value:
                value.pop("notify", None)
        return super()._prepare_input(value)

    class InfoFields(UserEntry.Info):
        proxy_status: Virtual[str] = None
        name: Annotated[WindowsNameString, legacy(group="Info", name="Name")] = Field(
            default_factory=lambda: "新账号", description="账号名称"
        )
        notes: Annotated[
            str, legacy(group="Info", name="Notes"), ui(widget="textarea")
        ] = Field(default_factory=lambda: "无", description="备注")
        remained_day: Annotated[
            int,
            Field(ge=-1, le=9999),
            none_as(-1),
            legacy(group="Info", name="RemainedDay"),
        ] = Field(default_factory=lambda: -1, description="剩余天数")
        enabled: Annotated[bool, legacy(group="Info", name="Status")] = Field(
            default_factory=lambda: True, description="是否启用"
        )
        if_script_after_task: Annotated[
            bool, legacy(group="Info", name="IfScriptAfterTask")
        ] = Field(default_factory=lambda: False, description="是否在任务后执行脚本")
        if_script_before_task: Annotated[
            bool, legacy(group="Info", name="IfScriptBeforeTask")
        ] = Field(default_factory=lambda: False, description="是否在任务前执行脚本")
        script_after_task: Annotated[
            FilePath, legacy(group="Info", name="ScriptAfterTask")
        ] = Field(default_factory=lambda: None, description="任务后脚本路径")
        script_before_task: Annotated[
            FilePath, legacy(group="Info", name="ScriptBeforeTask")
        ] = Field(default_factory=lambda: None, description="任务前脚本路径")
        id: Annotated[
            str,
            legacy(group="Game", name="Account"),
            encrypted(),
            legacy(group="Info", name="Id"),
        ] = Field(
            default_factory=lambda: "",
            description="登录账号（手机号/邮箱；留空沿用 zzz-od 已保存的登录态）",
        )
        password: Annotated[
            str,
            legacy(group="Game", name="Password"),
            encrypted(),
            legacy(group="Info", name="Password"),
        ] = Field(
            default_factory=lambda: "",
            description="登录密码（DPAPI 加密落盘，注入/回读写 game_account.yml 时经 get/set 自动加解密）",
        )
        mode: Annotated[
            Literal["shared", "independent", "native"],
            legacy(
                group="Info",
                name="Mode",
                convert=_utils_constants.normalize_base_source,
            ),
            ui(options=["independent", "native"]),
            legacy(group="Info", name="Base"),
        ] = Field(
            default_factory=lambda: "independent",
            description="base 来源（shared=共享/independent=独立/native=原生）",
        )
        if_quick_config: Annotated[
            bool,
            ui(visibility=UiVisibility.HIDE),
            legacy(group="Info", name="IfQuickConfig"),
        ] = Field(
            default_factory=lambda: True,
            description="是否启用覆写常规配置（已封锁，仅保留字段兼容存量数据：原生来源在 load/update 归一为关，共享/独立来源不消费本开关）",
        )
        launcher_mode: Annotated[
            Literal["自动", "原始", "集成"], legacy(group="Info", name="LauncherMode")
        ] = Field(
            default_factory=lambda: "自动",
            description="一条龙启动器选择（原生/独立两态通用）： 自动 = 优先用「上次成功」的启动器，启动失败自动换另一个重试并记住下一次 成功的那个；原始/集成 = 固定用对应启动器（对应 exe 未安装时回退可用项）",
        )
        slot_idx: Annotated[
            int,
            Field(ge=-1, le=9999),
            ui(visibility=UiVisibility.HIDE),
            legacy(group="Info", name="SlotIdx"),
        ] = Field(
            default_factory=lambda: -1,
            description="绑定的 zzz-od 实例槽下标（运行/配置会话内临时合成视图写回原生配置，非持久注册）：-1=未分配，首次运行或 「在一条龙内配置」时自动分配空闲 idx 并锁定该槽至会话结束， 此后配置会话与运行时注入都固定使用该槽。新槽从 MAS_SLOT_BASE（1001）起， 退到一条龙「升序找最小空号」够不到的高位段（上限 9999 与之一致放宽）",
        )

    info: InfoFields = Field(default_factory=InfoFields)

    class NotifyFields(UserEntry.Notify):
        if_send_statistic: Annotated[
            bool,
            legacy(group="Notify", name="IfSendStatistic"),
            ui(visibility=lambda entry: entry._notify_visibility()),
        ] = Field(default_factory=lambda: False, description="是否发送账号统计信息")
        push_log_mode: Annotated[
            Literal["关闭", "逐条", "汇总"],
            legacy(group="Notify", name="PushLogMode"),
            ui(visibility=lambda entry: entry._notify_visibility()),
        ] = Field(
            default_factory=lambda: "汇总",
            description="任务报告节点详情的推送模式（运行记录 diff 出的各任务结果）： 关闭 = 不采集；逐条 = 逐条带回时间戳；汇总 = 按状态聚合",
        )

    notify: NotifyFields = Field(default_factory=NotifyFields)

    class OneDragonFields(ConfigGroup):
        after_done: Annotated[
            Literal["无", "关闭游戏", "关机"],
            legacy(group="OneDragon", name="AfterDone"),
        ] = Field(
            default_factory=lambda: "关闭游戏",
            description="游戏结束后操作（仅 MAS 拉起的一条龙运行消费：CLI 传参 --close-game / --shutdown 60；无=不传参，游戏保持运行。 与一条龙原生 GUI 的「结束后」下拉无关——原生 after_done 只在 从 GUI 内启动运行时被消费，CLI 路径不读它）",
        )

        app_list: Annotated[str, legacy(group="OneDragon", name="AppList")] = Field(
            default_factory=lambda: "[]",
            description='一条龙任务编排（JSON 数组字符串 [{"app_id": "...", "enabled": true}, ...]， 数组顺序即执行顺序；enabled=false 的任务由 zzz-od 跳过）',
        )

    one_dragon: OneDragonFields = Field(default_factory=OneDragonFields)
    custom_webhooks: Annotated[
        ConfigCollection[Webhook], legacy(group="", name="Notify_CustomWebhooks")
    ] = collection(Webhook)

    def getTags(self) -> list[dict[str, str]]:
        tags = []
        last_status = self.data.last_proxy_status
        tags.append(
            {
                "text": f"上次：{_tag_last_status(last_status)}",
                "color": "red" if last_status == "失败" else "green",
            }
        )
        base = str(self.info.mode or "independent")
        if base == "independent":
            try:
                app_list = json.loads(self.one_dragon.app_list or "[]")
            except (TypeError, ValueError):
                app_list = []
            if not isinstance(app_list, list):
                app_list = []
            enabled_count = sum(
                (
                    1
                    for item in app_list
                    if isinstance(item, dict) and item.get("enabled")
                )
            )
            if enabled_count > 0:
                tags.append({"text": f"一条龙：{enabled_count} 项", "color": "orange"})
            else:
                tags.append({"text": "一条龙：未编排", "color": "orange"})
        remained_day = self.info.remained_day
        if remained_day == -1:
            tag_color = "gold"
        elif remained_day == 0:
            tag_color = "red"
        elif remained_day <= 3:
            tag_color = "orange"
        elif remained_day <= 7:
            tag_color = "yellow"
        elif remained_day <= 30:
            tag_color = "blue"
        else:
            tag_color = "green"
        tags.append(
            {
                "text": f"剩余天数：{remained_day}天"
                if remained_day >= 0
                else "剩余天数：无期限",
                "color": tag_color,
            }
        )
        notes = self.info.notes
        tags.append(
            {
                "text": f"备注：{notes}"
                if len(notes) <= 20
                else f"备注：{notes[:20]}...",
                "color": "pink",
            }
        )
        return tags

    @classmethod
    def normalize_payload(cls, data):
        normalized_data = deepcopy(data) if isinstance(data, dict) else {}
        normalized_data = cls._prepare_input(normalized_data)
        info = normalized_data.get("info")
        if (
            isinstance(info, dict)
            and _utils_constants.normalize_base_source(info.get("mode")) == "native"
        ):
            info["if_quick_config"] = False
        return normalized_data

    @virtual_field("info.tags")
    def compute_tags(self) -> list[TagItem]:
        try:
            return [TagItem(**item) for item in self.getTags()]
        except Exception as exc:
            return [TagItem(text=str(exc), color="red")]

    @virtual_field("info.proxy_status")
    def plugin_proxy_status(self) -> str:
        return self.data.last_proxy_status

    @model_validator(mode="before")
    @classmethod
    def normalize_native_patch(cls, data: Any) -> Any:
        """显式设为原生来源时清理注入编排，保留旧更新入口语义。"""
        if not isinstance(data, dict):
            return data
        data = cls._prepare_input(data)
        info = data.get("info")
        if (
            not isinstance(info, dict)
            or _utils_constants.normalize_base_source(info.get("mode")) != "native"
        ):
            return data
        # 宿主校验差量时会用已有分组补齐未提交的字段，切换来源的清理由信号执行。
        if isinstance(data.get("one_dragon"), cls.OneDragonFields):
            return data
        normalized = deepcopy(data)
        normalized["info"]["if_quick_config"] = False
        normalized.setdefault("one_dragon", {})["app_list"] = "[]"
        return normalized

    async def _activate_from_payload(
        self, payload: dict[str, Any], *, regenerate_uuids: bool = False
    ) -> None:
        await super()._activate_from_payload(
            self.normalize_payload(payload), regenerate_uuids=regenerate_uuids
        )

    @staticmethod
    async def apply_config_source(
        user: "ZzzOdUserConfig", event: FieldChangeEvent
    ) -> None:
        if event.value != "native":
            return
        if user.info.if_quick_config:
            user.info.if_quick_config = False
        if user.one_dragon.app_list != "[]":
            user.one_dragon.app_list = "[]"
        await user.commit()


ZzzOdUserConfig.connect(
    ZzzOdUserConfig.apply_config_source, phase="runtime", group="info", field="mode"
)


class ZzzOdConfig(ScriptEntry):
    game: Annotated[
        ClientBinding,
        ui(
            visibility=lambda entry: (
                UiVisibility.SHOW if entry.game_options.enabled else UiVisibility.HIDE
            )
        ),
    ] = Field(default_factory=ClientBinding)
    "绝区零一条龙配置（zzz-od 线）"

    class GameFields(ConfigGroup):
        account_switch: Annotated[
            Literal["单实例切换", "多实例切换", "MAS切换"],
            ui(options=["单实例切换", "多实例切换"]),
            legacy(group="Game", name="AccountSwitch"),
        ] = Field(
            default_factory=lambda: "单实例切换",
            description="多账号账号切换方式（托管级下拉，value 对应 manager 的分派分支）： 单实例切换（默认，推荐）= 逐账号独立会话：注入该账号配置 → 单实例 运行（仅运行当前，无槽间切换）→ 跑完关闭 → 下一个账号。失败域 隔离最好，重试只重启失败账号； 多实例切换（不推荐）= 全部启用账号合并为一轮多账号运行，一条龙内部 依次切换账号。总时长最短，但单槽失败会拖整轮重试、切换次数随 账号数线性增长； MAS切换 = MAS 侧 OCR 操控游戏完成账号切换后交一条龙运行（暂未开放）。",
        )

        arguments: Annotated[
            CliArgumentString, legacy(group="Game", name="Arguments")
        ] = Field(default_factory=lambda: "", description="游戏启动参数")

        close_on_finish: Annotated[bool, legacy(group="Game", name="CloseOnFinish")] = (
            Field(
                default_factory=lambda: True,
                description="任务结束后由 MAS 关闭游戏（收尾/手动停止时按进程名结束游戏本体， 覆盖失败重试与手动停止场景，是「结束后操作」的兜底）。与账号级 OneDragon.after_done 下发的 --close-game 相互独立，同时配置会各 执行一次（无害）",
            )
        )

        enabled: Annotated[bool, legacy(group="Game", name="Enabled")] = Field(
            default_factory=lambda: False,
            description="是否由 MAS 管理游戏进程（任务前启动游戏由此开关总控）",
        )

        launch_before_task: Annotated[
            bool, legacy(group="Game", name="LaunchBeforeTask")
        ] = Field(
            default_factory=lambda: False,
            description="任务前由 MAS 启动游戏（检测到游戏进程正在运行时跳过重复启动）",
        )

        path: Annotated[FilePath, legacy(group="Game", name="Path")] = Field(
            default_factory=lambda: None,
            description="游戏路径（游戏本体 ZenlessZoneZero.exe）",
        )

        wait_time: Annotated[
            int, Field(ge=0, le=9999), none_as(0), legacy(group="Game", name="WaitTime")
        ] = Field(
            default_factory=lambda: 60,
            description="启动游戏后的等待时间（秒）",
        )

    game_options: GameFields = Field(default_factory=GameFields)

    class InfoFields(ScriptEntry.Info):
        name: Annotated[str, legacy(group="Info", name="Name")] = Field(
            default_factory=lambda: "新绝区零一条龙托管", description="托管名称"
        )

        root_path: Annotated[FolderPath, legacy(group="Info", name="RootPath")] = Field(
            default_factory=lambda: None,
            description="zzz-od 安装根目录（含 OneDragon 启动器、src 与 config）",
        )

    info: InfoFields = Field(default_factory=InfoFields)

    class RunFields(ConfigGroup):
        hard_time_limit: Annotated[
            int,
            Field(ge=1, le=9999),
            none_as(1),
            legacy(group="Run", name="HardTimeLimit"),
        ] = Field(
            default_factory=lambda: 120,
            description="单账号运行总时限（分钟），包含等待和全部重试",
        )

        proxy_times_limit: Annotated[
            int,
            Field(ge=0, le=9999),
            none_as(0),
            legacy(group="Run", name="ProxyTimesLimit"),
        ] = Field(default_factory=lambda: 0, description="每日代理次数上限")

        run_time_limit: Annotated[
            int,
            Field(ge=1, le=9999),
            none_as(1),
            legacy(group="Run", name="RunTimeLimit"),
        ] = Field(
            default_factory=lambda: 40,
            description="单次运行超时时间（分钟）；这是日志停滞超时（latest_time 距今），不是 总时长上限——一条龙持续写日志就不会触发；启动器层故障（不写应用层 日志）也靠它兜底超时后切换启动器",
        )

        run_times_limit: Annotated[
            int,
            Field(ge=1, le=9999),
            none_as(1),
            legacy(group="Run", name="RunTimesLimit"),
        ] = Field(default_factory=lambda: 3, description="单次任务重试次数")

        failure_replay_enabled: Annotated[
            bool, ui(span=8), legacy(group="Run", name="failure_replay_enabled")
        ] = Field(default=False, description="OBS 失败回放")

    run: RunFields = Field(default_factory=RunFields)

    @ui_visibility("run.failure_replay_enabled")
    def _failure_replay_visibility(self) -> UiVisibility:
        return (
            UiVisibility.SHOW
            if Plugin.services.get("obs.save_replay") is not None
            else UiVisibility.HIDE
        )

    users: ConfigCollection[ZzzOdUserConfig] = collection(ZzzOdUserConfig)

    async def _activate_from_payload(
        self, payload: dict[str, Any], *, regenerate_uuids: bool = False
    ) -> None:
        """在集合激活前将旧账号集合交给插件宿主约定的 users 字段。"""
        normalized = deepcopy(payload)
        if "UserData" in normalized:
            normalized.setdefault("users", normalized.pop("UserData"))
        await super()._activate_from_payload(
            normalized, regenerate_uuids=regenerate_uuids
        )

    def create_restore_service(
        self, user_id: str, *, force: bool = False
    ) -> "restore_sdk.ConfigRestoreService":
        from auto_mas_core import Config
        from auto_mas_core.host.utils_common_config import restore

        from .tools.restore_service import RESTORE_POOLS

        return restore.build_restore_service(
            restore.RestoreContext(
                config=Config,
                script_config=self,
                script_id=str(self.uid),
                user_id=user_id,
                force=force,
            ),
            RESTORE_POOLS,
        )
