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

"""直控模式：实例原生配置的页面编辑原语（强绑定 one_dragon 原始 YAML）。

与注入模式的字段化配置（ConfigItem 为事实源、运行时注入绑定槽）不同，
直控页面直接读写所选实例目录下的 ``game_account.yml``、``game.yml`` 与
``one_dragon/_group.yml``——页面即 zzz-od 原生配置编辑器的 web 化入口，
保存立即落盘，不经过注入/备份/恢复，所见即所得。

- 账号字段：数据驱动元数据表（键 = zzz-od YAML 字段名），白名单过滤写回；
- 启动参数：固定字段集（含 dx12 便捷开关，写回时合并进高级参数），
  白名单过滤、值未变跳过；
- 任务编排：读取原生 ``app_list``（enabled 保持原样）并与应用目录可选项
  合并；保存时只把启用项写回 ``_group.yml``（缺席 = 不加入编排，与
  zzz-od 原生语义一致）。
"""

from typing import Any

from auto_mas_core.host.models_schema import ComboBoxItem

from .zzz_od_config import (
    _YAML_LOCK,
    DEFAULT_GAME_ACCOUNT,
    DEFAULT_GAME_LAUNCH_ARGS,
    ZZZOD_GAME_LANGUAGE_LABELS,
    ZZZOD_GAME_REGION_LABELS,
    instance_dir,
    merge_dx12_argument,
    normalize_app_group_entries,
    read_app_group,
    read_game,
    read_game_account,
    read_instance_run,
    split_dx12_argument,
    write_app_group,
    write_game,
    write_game_account,
    write_instance_run,
)

# 运行实例白名单（one_dragon.yml 的 instance_run 原生取值）
NATIVE_INSTANCE_RUN_OPTIONS = ("仅运行当前", "全部实例")


def _native_default(key: str) -> str:
    """zzz-od 账号字段的默认值（game_account.yml 只持久化非默认字段）。"""

    value = DEFAULT_GAME_ACCOUNT.get(key)
    return "" if value is None else str(value)


# 直控账号字段元数据：key = game_account.yml 字段名；value 在读取时合并
# DEFAULT_GAME_ACCOUNT 默认值（zzz-od 只持久化非默认字段，缺失即默认）。
# 顺序即页面栅格顺序（两列一行）：账号/密码同行（多账号切换需要两者配套）。
_NATIVE_ACCOUNT_FIELDS: list[dict[str, Any]] = [
    {
        "key": "game_region",
        "title": "游戏区服",
        "options": [
            {"label": label, "value": value}
            for value, label in ZZZOD_GAME_REGION_LABELS.items()
        ],
    },
    {"key": "game_path", "title": "游戏路径", "options": []},
    {"key": "account", "title": "账号", "options": []},
    {"key": "password", "title": "密码", "options": []},
    {"key": "bilibili_account_name", "title": "B服账号名", "options": []},
    {
        "key": "game_language",
        "title": "游戏语言",
        "options": [
            {"label": label, "value": value}
            for value, label in ZZZOD_GAME_LANGUAGE_LABELS.items()
        ],
    },
]


def read_native_account_fields(root, slot_idx: int) -> list[dict]:
    """读取实例原生账号配置为字段列表（缺失字段合并默认值，与一条龙 GUI 一致）。"""

    data = read_game_account(instance_dir(root, int(slot_idx)))
    fields: list[dict] = []
    for meta in _NATIVE_ACCOUNT_FIELDS:
        key = str(meta["key"])
        value = data.get(key)
        if value is None:
            value = _native_default(key)
        fields.append(
            {
                "key": key,
                "title": meta["title"],
                "value": "" if value is None else str(value),
                "options": [ComboBoxItem(**o) for o in meta["options"]],
            }
        )
    return fields


def save_native_account_fields(root, slot_idx: int, values: dict[str, str]) -> None:
    """白名单过滤后写回实例原生 game_account.yml（页面所见即所得）。

    与 zzz-od 行为对齐：值未变即跳过（既不强制写空、也不污染原文件）；
    值变化时全部 patch（含「= 默认」的回退操作——清空密码、改国服必须落盘）。

    判断分支：
    - 字段原文件缺失 + 提交值 = 默认 → 跳过（保持文件干净，与原生 GUI 同步）
    - 字段原文件缺失 + 提交值 ≠ 默认 → 落盘（首次设置）
    - 字段原文件有值 + 提交值相同 → 跳过（值未变）
    - 字段原文件有值 + 提交值不同 → 落盘（含清空回默认：删字段）
    """

    # 读快照→算补丁→写盘全程持锁：前端逐字段保存是并发请求，
    # 快照在锁外读取会让后完成的整组提交覆盖先落盘的字段变更
    with _YAML_LOCK:
        from auto_mas_core.host.utils import io as _utils_io

        allowed = {meta["key"] for meta in _NATIVE_ACCOUNT_FIELDS}
        unknown = {str(k) for k in values} - allowed
        if unknown:
            raise ValueError(f"不支持的账号配置字段: {', '.join(sorted(unknown))}")

        slot_path = instance_dir(root, int(slot_idx)) / "game_account.yml"
        existing = _utils_io.read_dict_file(slot_path, allow_empty=True)
        patch: dict[str, str] = {}
        for raw_k, raw_v in values.items():
            key = str(raw_k)
            new_val = str(raw_v)
            default = _native_default(key)
            old_val = existing.get(key)
            if old_val is None:
                # 原文件缺失：值=默认则保持文件干净不写
                if new_val != default:
                    patch[key] = new_val
                continue
            # 原文件有值：值未变就跳过
            if str(old_val) == new_val:
                continue
            patch[key] = new_val
        if patch:
            write_game_account(slot_path.parent, patch)


def read_native_launch_args(root, slot_idx: int) -> dict[str, Any]:
    """读取实例原生启动参数（game.yml，缺失字段合并上游 BasicGameConfig 默认值）。

    ``-use-d3d12`` 从高级参数拆出为独立 ``dx12`` 开关（MAS 便捷字段，与
    注入模式同构）；返回的 ``launch_argument_advance`` 只含其余参数。
    """

    data = read_game(instance_dir(root, int(slot_idx)))
    has_dx12, advance_rest = split_dx12_argument(
        str(data.get("launch_argument_advance") or "")
    )
    merged: dict[str, Any] = {"dx12": has_dx12, "launch_argument_advance": advance_rest}
    for key, default in DEFAULT_GAME_LAUNCH_ARGS.items():
        if key == "launch_argument_advance":
            continue
        value = data.get(key)
        merged[key] = default if value is None else value
    return merged


def save_native_launch_args(root, slot_idx: int, values: dict[str, Any]) -> None:
    """白名单过滤后写回实例原生 game.yml 启动参数（页面所见即所得）。

    与 :func:`save_native_account_fields` 同款「值未变跳过」语义；布尔字段
    按真值比较（关闭总开关等「回默认」操作同样落盘覆盖）。``dx12`` 开关
    合并进 ``launch_argument_advance`` 后落盘（game.yml 无独立键）；六键
    之外的 game.yml 内容（HDR、输入方式等）原样保留。
    """

    unknown = set(values) - set(DEFAULT_GAME_LAUNCH_ARGS) - {"dx12"}
    if unknown:
        raise ValueError(f"不支持的启动参数字段: {', '.join(sorted(unknown))}")

    # 读快照→算补丁→写盘全程持锁：前端逐字段保存是并发请求，
    # 快照在锁外读取会让后完成的整组提交覆盖先落盘的字段变更
    with _YAML_LOCK:
        slot_dir = instance_dir(root, int(slot_idx))
        existing = read_game(slot_dir)
        patch: dict[str, Any] = {}
        for key, new_val in values.items():
            # dx12 与 launch_argument_advance 由下方合并块统一处理（写盘前合并）
            if key in ("dx12", "launch_argument_advance"):
                continue
            if key not in DEFAULT_GAME_LAUNCH_ARGS:
                continue
            expected_type = type(DEFAULT_GAME_LAUNCH_ARGS[key])
            if expected_type is bool:
                new_val = bool(new_val)
            else:
                new_val = str(new_val or "").strip()
            old_val = existing.get(key)
            # 原文件缺失 + 新值=默认 → 保持文件干净不写
            if old_val is None and new_val == DEFAULT_GAME_LAUNCH_ARGS[key]:
                continue
            # 值未变跳过；其余（含改回默认）落盘
            if old_val is not None and expected_type is bool:
                if bool(old_val) == new_val:
                    continue
            elif old_val is not None and str(old_val) == new_val:
                continue
            patch[key] = new_val
        if "launch_argument_advance" in values or "dx12" in values:
            # 合并基准与 dx12 状态都取「本次提交值，缺省回落磁盘现值」——
            # 单字段提交时（只点 dx12 / 只改高级参数）不能把另一侧未提交的
            # 磁盘状态当默认值覆盖掉
            advance_base = (
                str(values["launch_argument_advance"] or "")
                if "launch_argument_advance" in values
                else str(existing.get("launch_argument_advance") or "")
            )
            if "dx12" in values:
                dx12_val = bool(values["dx12"])
            else:
                has_dx12_disk, _ = split_dx12_argument(
                    str(existing.get("launch_argument_advance") or "")
                )
                dx12_val = has_dx12_disk
            merged_advance = merge_dx12_argument(advance_base, dx12_val)
            old_advance = existing.get("launch_argument_advance")
            if old_advance is None:
                if (
                    merged_advance
                    != DEFAULT_GAME_LAUNCH_ARGS["launch_argument_advance"]
                ):
                    patch["launch_argument_advance"] = merged_advance
            elif str(old_advance) != merged_advance:
                patch["launch_argument_advance"] = merged_advance
        if patch:
            write_game(slot_dir, patch)


def _dedupe_app_group(items: list[dict]) -> list[dict]:
    """按首次出现去重，避免重复 app_id 破坏原位映射。"""

    deduped: list[dict] = []
    seen: set[str] = set()
    for item in items:
        app_id = item["app_id"]
        if app_id in seen:
            continue
        seen.add(app_id)
        deduped.append(dict(item))
    return deduped


def _normalize_priority(raw: Any) -> int | None:
    """保留上游 int | None 排序语义，不把缺失值强转有限整数。"""

    return raw if type(raw) is int else None


def _build_native_tasks_from_entries(
    entries: list[dict], catalog: list[dict]
) -> list[dict]:
    """基于单份已读 ``_group.yml`` 快照与目录构建可见任务列表。"""

    default_book = {
        str(item.get("app_id")): item for item in catalog if item.get("default_group")
    }
    tasks: list[dict] = []
    known: set[str] = set()
    for item in entries:
        app_id = str(item.get("app_id") or "").strip()
        if not app_id or app_id in known:
            continue
        known.add(app_id)
        meta = default_book.get(app_id)
        if meta is None:
            continue
        tasks.append(
            {
                "app_id": app_id,
                "enabled": bool(item.get("enabled")),
                "app_name": str(meta.get("app_name") or app_id),
                "default_group": True,
                "configurable": bool(meta.get("configurable", False)),
                "jump": bool(meta.get("jump", False)),
                "priority": _normalize_priority(meta.get("priority")),
            }
        )
    new_tasks: list[dict] = []
    for item in catalog:
        app_id = str(item.get("app_id") or "").strip()
        if not app_id or not item.get("default_group") or app_id in known:
            continue
        new_tasks.append(
            {
                "app_id": app_id,
                "enabled": False,
                "app_name": str(item.get("app_name") or app_id),
                "default_group": True,
                "configurable": bool(item.get("configurable", False)),
                "jump": bool(item.get("jump", False)),
                "priority": _normalize_priority(item.get("priority")),
            }
        )
    return new_tasks + tasks


def read_native_tasks(root, slot_idx: int, catalog: list[dict]) -> list[dict]:
    """读取实例原生任务编排并合并应用目录可选项（供前端渲染任务卡片）。

    对齐上游 ``ApplicationGroupConfig.update_full_app_list``：
    - 仅展示仍属于默认组目录的任务（已卸载/非默认组历史项在写回时原位保留）；
    - 目录中尚未落盘的默认组新任务（enabled=False）按目录默认顺序置前，
      已落盘项保持原生 ``app_list`` 顺序与启用状态。
    """

    entries = read_app_group(instance_dir(root, int(slot_idx)))
    return _build_native_tasks_from_entries(entries, catalog)


class NativeTaskOrderConflictError(ValueError):
    """直控任务显式排序提交时，磁盘上的可见任务顺序已与客户端基线不一致。"""


def save_native_tasks(root, slot_idx: int, tasks: list[dict]) -> None:
    """整表写回实例原生任务编排：保留完整顺序与启用状态（含未启用项）。

    保留对外整表替换契约（如传 ``[]`` 清空编排）；前端拖拽/一键整理走
    :func:`reorder_native_tasks`，单项开关走 :func:`toggle_native_task`。
    """

    write_app_group(instance_dir(root, int(slot_idx)), tasks)


def reorder_native_tasks(
    root,
    slot_idx: int,
    task_order: list[str],
    catalog: list[dict] | None = None,
    expected_order: list[str] | None = None,
) -> None:
    """显式排序写回实例原生任务编排（拖拽 / 一键整理，仅提交 ID 顺序）。

    对齐上游 ``set_app_order`` + ``save_app_list``：
    - 若传入 ``expected_order``，先在锁内比对当前可见任务顺序，发现外部已改序时
      抛 :class:`NativeTaskOrderConflictError` 拒绝覆盖；
    - 已落盘项的 ``enabled`` 以最新磁盘 ``_group.yml`` 为准，不覆盖外部开关改动；
    - 首次纳入保存顺序的未落盘临时项默认为 ``enabled=False``；
    - ``_group.yml`` 中已卸载或非默认组的隐藏历史项原位保留，不被误删，也不允许被改序。
    """

    ordered_ids: list[str] = []
    seen: set[str] = set()
    for raw_id in task_order:
        app_id = str(raw_id or "").strip()
        if not app_id or app_id in seen:
            continue
        seen.add(app_id)
        ordered_ids.append(app_id)

    registered_ids = (
        {
            str(item.get("app_id"))
            for item in catalog
            if item.get("default_group") and str(item.get("app_id") or "").strip()
        }
        if catalog is not None
        else None
    )
    if registered_ids is not None:
        invalid = [app_id for app_id in ordered_ids if app_id not in registered_ids]
        if invalid:
            raise ValueError(f"任务 {invalid[0]} 不在默认一条龙目录中")

    with _YAML_LOCK:
        slot_dir = instance_dir(root, int(slot_idx))
        all_apps = _dedupe_app_group(
            normalize_app_group_entries(read_app_group(slot_dir))
        )
        if expected_order is not None:
            expected_ids = [
                str(raw_id).strip() for raw_id in expected_order if str(raw_id).strip()
            ]
            if catalog is not None:
                current_visible = [
                    str(item["app_id"])
                    for item in _build_native_tasks_from_entries(all_apps, catalog)
                ]
            else:
                current_visible = [item["app_id"] for item in all_apps]
            if current_visible != expected_ids:
                raise NativeTaskOrderConflictError(
                    "一条龙任务顺序已在外部变更，已刷新最新顺序，请重试"
                )
        existing_map = {item["app_id"]: item for item in all_apps}
        ordered_entries: list[dict] = []
        for app_id in ordered_ids:
            if app_id in existing_map:
                ordered_entries.append(dict(existing_map[app_id]))
            else:
                entry = {"app_id": app_id, "enabled": False}
                ordered_entries.append(entry)
                all_apps.append(dict(entry))
        visible_ids = set(ordered_ids)
        active_indices = [
            idx for idx, item in enumerate(all_apps) if item["app_id"] in visible_ids
        ]
        for idx, item in zip(active_indices, ordered_entries, strict=True):
            all_apps[idx] = item
        write_app_group(slot_dir, all_apps)


def toggle_native_task(
    root,
    slot_idx: int,
    app_id: str,
    enabled: bool,
    catalog: list[dict] | None = None,
) -> None:
    """单项任务开关：基于磁盘最新 ``_group.yml`` 合并写回，不把其他未落盘新任务写入。

    对齐上游 ``ApplicationGroupConfig.set_app_enable`` + ``save_app_list``：
    - 提供 ``catalog`` 时先校验目标属于默认组目录（隐藏历史项不可通过开关篡改）；
    - 已落盘项：仅更新其 ``enabled``，保留磁盘最新顺序；
    - 未落盘临时项关闭：不落盘（no-op）；
    - 未落盘临时项启用：仅将该项按头部可见位置纳入已保存序列，其余临时项仍保持
      未落盘，隐藏的历史项原位不动。
    """

    target_id = str(app_id or "").strip()
    if not target_id:
        raise ValueError("应用 ID 不能为空")
    registered_ids = (
        {
            str(item.get("app_id"))
            for item in catalog
            if item.get("default_group") and str(item.get("app_id") or "").strip()
        }
        if catalog is not None
        else None
    )
    if registered_ids is not None and target_id not in registered_ids:
        raise ValueError(f"任务 {target_id} 不在默认一条龙目录中")
    with _YAML_LOCK:
        slot_dir = instance_dir(root, int(slot_idx))
        all_apps = _dedupe_app_group(
            normalize_app_group_entries(read_app_group(slot_dir))
        )
        for item in all_apps:
            if item["app_id"] == target_id:
                item["enabled"] = bool(enabled)
                write_app_group(slot_dir, all_apps)
                return
        if not enabled:
            return
        if registered_ids is not None:
            active_ids = {
                item["app_id"] for item in all_apps if item["app_id"] in registered_ids
            } | {target_id}
        else:
            active_ids = {item["app_id"] for item in all_apps} | {target_id}
        target_entry = {"app_id": target_id, "enabled": True}
        ordered_active = [target_entry] + [
            item for item in all_apps if item["app_id"] in active_ids
        ]
        all_apps.append(dict(target_entry))
        active_indices = [
            idx for idx, item in enumerate(all_apps) if item["app_id"] in active_ids
        ]
        for idx, item in zip(active_indices, ordered_active, strict=True):
            all_apps[idx] = item
        write_app_group(slot_dir, all_apps)


def read_native_instance_run(root) -> str:
    """读取 one_dragon.yml 的 instance_run 原值（仅运行当前 / 全部实例）。

    值缺失或异常时回退「全部实例」——对齐上游 one_dragon_config 的
    InstanceRun.ALL 默认：键缺失时实际行为就是跑全部实例，页面显示必须
    与之一致（回退「仅运行当前」会让显示与行为相反，且用户无法真正
    选定该值——下拉恒等不触发 @change，保存又因值相同被跳过）。
    白名单外的历史值保持原样返回（不覆盖会话期间由 --instance 临时
    切换的值）。
    """

    value = read_instance_run(root)
    if not value:
        return NATIVE_INSTANCE_RUN_OPTIONS[1]
    return str(value)


def save_native_instance_run(root, value: str) -> None:
    """白名单校验后写回 one_dragon.yml 的 instance_run（仅运行当前 / 全部实例）。"""

    if value not in NATIVE_INSTANCE_RUN_OPTIONS:
        raise ValueError(f"不支持的运行实例取值: {value}")
    write_instance_run(root, str(value))
