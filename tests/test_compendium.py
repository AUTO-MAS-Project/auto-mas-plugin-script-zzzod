"""副本选项应来自安装目录，任务编辑与保存使用相同的副本范围。"""

import json
from unittest.mock import AsyncMock, Mock

import pytest
from auto_mas_core.host.config import ConfigCollection, config_manager
from auto_mas_core.host.models_task import TaskItem, TaskScriptItem, TaskUserItem
from auto_mas_core.host.utils import io

from zzzod_adapter import auto_proxy
from zzzod_adapter.config import ZzzOdConfig, ZzzOdUserConfig
from zzzod_adapter.config_context import ZzzOdContext
from zzzod_adapter.expander import ZzzOdExpander
from zzzod_adapter.service import ZzzOdService
from zzzod_adapter.tools import instance_dir, write_app_group
from zzzod_adapter.tools.app_options import app_config_path, read_app_config
from zzzod_adapter.tools.compendium import coffee_options, train_categories


@pytest.mark.parametrize("content", [None, "null", "[broken"])
@pytest.mark.parametrize(
    ("name", "read_options"),
    [
        ("compendium_data.yml", train_categories),
        ("coffee_data.yml", lambda root: coffee_options(root, day=1)),
    ],
)
def test_invalid_required_option_resources(tmp_path, content, name, read_options):
    directory = tmp_path / "assets" / "game_data"
    directory.mkdir(parents=True)
    resource = directory / name
    if content is not None:
        resource.write_text(content, encoding="utf-8")
    with pytest.raises(io.ConfigCorruptedError) as error:
        read_options(tmp_path)
    assert error.value.path == resource


@pytest.fixture
async def plan_editor(tmp_path, monkeypatch):
    work_dir = tmp_path / "mas"
    work_dir.mkdir()
    monkeypatch.chdir(work_dir)
    root = tmp_path / "onedragon"
    (root / "src").mkdir(parents=True)
    (root / "config" / "01").mkdir(parents=True)
    (root / "config" / "one_dragon.yml").write_text(
        "instance_list: [{idx: 1, name: Test, active: true}]", encoding="utf-8"
    )
    assets = root / "assets" / "game_data"
    assets.mkdir(parents=True)
    (assets / "compendium_data.yml").write_text(
        """- tab_name: 训练
  category_list:
    - category_name: 专业挑战室
      mission_type_list: [{mission_type_name: 色雷斯人}]
    - category_name: 恶名狩猎
      mission_type_list: [{mission_type_name: 初生死路屠夫}]
""",
        encoding="utf-8",
    )
    scripts = ConfigCollection.build([ZzzOdConfig])
    await scripts.activate()
    uid = scripts.add(ZzzOdConfig, payload={"info": {"root_path": str(root)}})
    await scripts.commit()
    context = ZzzOdContext(scripts, flush=config_manager.flush, add_user=AsyncMock())
    return ZzzOdService(context), str(uid), root


async def test_hunt_options_are_scoped_without_changing_charge_plan(plan_editor):
    service, uid, _ = plan_editor
    hunt = await service.get_task_options(uid, "notorious_hunt")
    (category,) = hunt["trainCategories"]
    assert category["name"] == category["label"] == "恶名狩猎"
    assert [item["name"] for item in category["mission_types"]] == ["初生死路屠夫"]
    charge = await service.get_task_options(uid, "charge_plan")
    assert [item["label"] for item in charge["trainCategories"]] == [
        "专业挑战室",
        "恶名狩猎 深度追猎",
    ]


@pytest.mark.parametrize(
    ("category", "mission_type"),
    [
        ("专业挑战室", "色雷斯人"),
        ("专业挑战室", "初生死路屠夫"),
        ("恶名狩猎", "色雷斯人"),
    ],
)
async def test_reject_mismatched_hunt_plan_without_overwriting_progress(
    plan_editor, category, mission_type
):
    service, uid, root = plan_editor
    path = app_config_path(root, 1, "notorious_hunt")
    path.parent.mkdir()
    path.write_bytes(b"plan_list: [{plan_id: first, run_times: 2}]\n")
    original = path.read_bytes()
    valid = {
        "plan_id": "first",
        "category_name": "恶名狩猎",
        "mission_type_name": "初生死路屠夫",
    }
    invalid = {"category_name": category, "mission_type_name": mission_type}
    with pytest.raises(ValueError, match="恶名狩猎"):
        await service.save_app_config(
            uid, "", "notorious_hunt", {"plan_list": [valid, invalid]}, instance_idx=1
        )
    assert path.read_bytes() == original
    await service.save_app_config(
        uid, "", "notorious_hunt", {"plan_list": [valid]}, instance_idx=1
    )
    (saved,) = read_app_config(root, 1, "notorious_hunt")["plan_list"]
    assert saved["category_name"] == "恶名狩猎"
    assert saved["mission_type_name"] == "初生死路屠夫"
    assert saved["run_times"] == 2


@pytest.mark.parametrize("base", ["native", "independent"])
@pytest.mark.parametrize("enabled", [True, False])
async def test_existing_hunt_plan_checked_before_launch(
    plan_editor, monkeypatch, base, enabled
):
    service, sid, root = plan_editor
    script = service.context.script_config(sid)
    slot = 1 if base == "native" else 1001
    apps = [
        {"app_id": "notorious_hunt", "enabled": enabled},
        {"app_id": "charge_plan", "enabled": True},
    ]
    uid = script.users.add(
        ZzzOdUserConfig,
        payload={
            "Info": {"Base": base, "SlotIdx": slot},
            "OneDragon": {"AppList": json.dumps(apps)},
        },
    )
    await script.users.commit()
    task = TaskItem()
    await task.activate()
    rid = task.scripts.add(TaskScriptItem, payload={"info": {"script_id": sid}})
    await task.scripts.commit()
    run = task.scripts[rid]
    tid = run.users.add(TaskUserItem, payload={"info": {"user_id": str(uid)}})
    await run.users.commit()
    worker = auto_proxy.ZzzOdAutoProxyWorker(
        ZzzOdExpander(run, script), run.users[tid], script.users[uid]
    )
    worker.script_root_path = root
    worker._used_slots = AsyncMock(return_value=set())
    monkeypatch.setattr(worker, "run_user_scripts_before", AsyncMock())
    launcher = Mock(side_effect=RuntimeError("到达启动入口"))
    monkeypatch.setattr(auto_proxy, "resolve_launcher", launcher)

    bad = {
        "category_name": "专业挑战室",
        "mission_type_name": "色雷斯人",
        "run_times": 2,
    }
    for idx in (slot, 2):
        # 注入时以本次账号编排为准，磁盘上次保存的开关故意设为相反值。
        write_app_group(
            instance_dir(root, idx),
            apps
            if idx == 1
            else [{"app_id": "notorious_hunt", "enabled": idx == 2 or not enabled}],
        )
        io.write_file(
            app_config_path(root, idx, "notorious_hunt"), {"plan_list": [bad]}
        )
    io.write_file(app_config_path(root, slot, "charge_plan"), {"plan_list": [bad]})
    path = app_config_path(root, slot, "notorious_hunt")
    before = path.read_bytes()
    group = path.with_name("_group.yml")
    original_group = group.read_bytes()
    with auto_proxy.script_install.installation_access(root):
        if enabled:
            with pytest.raises(ValueError, match="恶名狩猎计划第 1 项"):
                await worker._run_attempts()
            launcher.assert_not_called()
            assert path.read_bytes() == before
            assert group.read_bytes() == original_group
            valid = dict(
                bad, category_name="恶名狩猎", mission_type_name="初生死路屠夫"
            )
            io.write_file(path, {"plan_list": [valid]})
        with pytest.raises(RuntimeError, match="到达启动入口"):
            await worker._run_attempts()
    assert (
        read_app_config(root, slot, "notorious_hunt")["plan_list"][0]["run_times"] == 2
    )
