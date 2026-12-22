"""将一条龙日志中的应用结果按实例归并为 LogFlow 节点。"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from hashlib import sha256

from auto_mas_core.log_flow import LineRule, Node, NodeAttribute, SimpleFlowDeclaration

INSTANCE_PATTERN = re.compile(r"开始加载实例配置 (\d+)\b")
TERMINAL_PATTERN = re.compile(r"指令\[ (.+?) \] 执行(成功|失败)(?: 返回状态 (.+))?$")
SKIPPED_PATTERN = re.compile(r"应用已完成 (.+)$")
_MONTHLY_DAYS = re.compile(r"资产记录：月卡剩余 (\d+) 天$")
LOG_TIME_START, LOG_TIME_END = 1, 13
LOG_TIME_FORMAT = "%H:%M:%S.%f"
_ENERGY = re.compile(r"剩余电量 (\d+)$")
_WARNING_REASONS = frozenset({"驱动盘数量已达到可拥有上限"})

DECLARATION = SimpleFlowDeclaration(
    rules=tuple(
        LineRule(match=pattern.pattern, node_type=kind)
        for kind, pattern in (
            ("instance", INSTANCE_PATTERN),
            ("terminal", TERMINAL_PATTERN),
            ("skipped", SKIPPED_PATTERN),
            ("monthly_days", _MONTHLY_DAYS),
        )
    )
)


@dataclass
class _InstanceNodes:
    applications: dict[str, tuple[Node, ...]] = field(default_factory=dict)
    energy: Node | None = None
    monthly_days: Node | None = None


class ZzzOdNodes:
    """保留真实终态与重跑顺序，同一应用的重试跳过只补缺失结果。"""

    def __init__(self, application_names: Iterable[str]) -> None:
        self._application_names = frozenset(application_names)
        self._instances: dict[int, _InstanceNodes] = {}

    def record_attempt(
        self, nodes: Iterable[Node], slots: Iterable[int], *, started_at: datetime
    ) -> None:
        allowed = frozenset(slots)
        current = next(iter(allowed)) if len(allowed) == 1 else None
        pending: dict[str, str] = {}
        for node in nodes:
            if node.node_type == "instance":
                match = INSTANCE_PATTERN.search(node.text)
                current = int(match[1]) if match is not None else None
                pending.clear()
                continue
            if current is None or current not in allowed:
                continue
            node = self._timestamp_node(node, started_at)
            state = self._instances.setdefault(current, _InstanceNodes())
            if node.node_type == "monthly_days" and (
                match := _MONTHLY_DAYS.search(node.text)
            ):
                days = int(match[1])
                previous = state.monthly_days
                state.monthly_days = node.model_copy(
                    update={
                        "node_type": "月卡剩余天数",
                        "text": f"📅 月卡剩余: {days} 天",
                        "status": "info",
                        "revision": previous.revision + 1
                        if previous is not None
                        else 1,
                        "attributes": (NodeAttribute(key="monthly_days", value=days),),
                    }
                )
                continue
            if node.node_type == "skipped" and (
                match := SKIPPED_PATTERN.search(node.text)
            ):
                title = match[1].strip()
                if title in self._application_names:
                    state.applications.setdefault(
                        title,
                        (
                            node.model_copy(
                                update={
                                    "node_type": "应用",
                                    "text": title,
                                    "status": "skipped",
                                    "revision": 1,
                                }
                            ),
                        ),
                    )
                pending.clear()
                continue
            if node.node_type != "terminal" or not (
                match := TERMINAL_PATTERN.search(node.text)
            ):
                continue
            title, result, detail = match.groups()
            if title not in self._application_names:
                if result == "失败" and detail in _WARNING_REASONS:
                    pending[title] = detail
                else:
                    pending.pop(title, None)
                continue
            if title != "通知" or result != "失败":
                self._record_application(state, node, title, result, detail, pending)
            pending.clear()

    @staticmethod
    def _timestamp_node(node: Node, started_at: datetime) -> Node:
        try:
            clock = datetime.strptime(
                node.text[LOG_TIME_START:LOG_TIME_END], LOG_TIME_FORMAT
            ).time()
        except ValueError:
            return node
        event = datetime.combine(started_at.date(), clock, tzinfo=started_at.tzinfo)
        if event < started_at - timedelta(hours=12):
            event += timedelta(days=1)
        return node.model_copy(update={"timestamp": event.timestamp()})

    @staticmethod
    def _record_application(
        state: _InstanceNodes,
        node: Node,
        title: str,
        result: str,
        detail: str | None,
        pending: Mapping[str, str],
    ) -> None:
        successful = result == "成功"
        previous = state.applications.get(title)
        revision = previous[0].revision + 1 if previous is not None else 1
        text = f"{title}（{detail}）" if detail and not successful else title
        application = node.model_copy(
            update={
                "node_type": "应用",
                "text": text,
                "status": "success" if successful else "failed",
                "revision": revision,
            }
        )
        warnings = (
            tuple(
                node.model_copy(
                    update={
                        "node_type": "异常",
                        "text": f"{title}（{reason}）",
                        "status": "exception",
                        "revision": revision,
                    }
                )
                for reason in dict.fromkeys(pending.values())
            )
            if successful
            else ()
        )
        state.applications.pop(title, None)
        state.applications[title] = (application, *warnings)
        if (
            successful
            and title == "体力刷本"
            and detail
            and (energy := _ENERGY.fullmatch(detail))
        ):
            state.energy = node.model_copy(
                update={
                    "node_type": "剩余体力",
                    "text": f"🔋 剩余体力: {energy[1]}",
                    "status": "info",
                    "revision": state.energy.revision + 1
                    if state.energy is not None
                    else 1,
                }
            )

    def preview_attempt(
        self, nodes: Iterable[Node], slots: Iterable[int], *, started_at: datetime
    ) -> "ZzzOdNodes":
        """预览本轮节点，保留前几轮已定稿的结果，等采集截止再写回。"""
        preview = ZzzOdNodes(self._application_names)
        preview._instances = {
            slot: replace(state, applications=state.applications.copy())
            for slot, state in self._instances.items()
        }
        preview.record_attempt(nodes, slots, started_at=started_at)
        return preview

    def for_account(self, slot_labels: Mapping[int, str]) -> tuple[Node, ...]:
        """按账号运行所属实例输出。原生一号多实例保留各实例的区分。"""
        nodes: list[Node] = []
        for slot, label in slot_labels.items():
            if (state := self._instances.get(slot)) is None:
                continue
            detail: list[tuple[str, Node]] = []
            for title, (application, *warnings) in state.applications.items():
                application_id = sha256(title.encode("utf-8")).hexdigest()[:24]
                detail.append((f"application/{application_id}", application))
                detail.extend(
                    (f"warning/{application_id}/{index}", warning)
                    for index, warning in enumerate(warnings)
                )
            if state.energy is not None:
                detail.append(("energy", state.energy))
            if state.monthly_days is not None:
                detail.append(("monthly_days", state.monthly_days))
            prefix = f"【{label}】" if len(slot_labels) > 1 else ""
            for key, node in detail:
                seq = len(nodes) + 1
                nodes.append(
                    node.model_copy(
                        update={
                            "sequence": seq,
                            "node_id": f"zzzod/{slot}/{key}",
                            "text": prefix + node.text,
                        }
                    )
                )
        return tuple(nodes)
