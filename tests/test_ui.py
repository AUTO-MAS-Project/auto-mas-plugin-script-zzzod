"""验证绝区零一条龙整页面板挂载、首次设置与 wheel 分发。"""

import json
import os
import re
import tomllib
from email.parser import BytesParser
from pathlib import Path
from shutil import copy2, copytree
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest
from app.api import plugin_router
from app.api._config_editors import config_editor_context
from app.api.scripts import router as scripts_router
from app.config import ConfigCollection, config_manager
from app.core import Config, Plugin
from app.core.i18n import I18nManager
from app.models.config import PluginRecord, PluginRegistryCollection
from app.plugin.calls import CallGate
from app.plugin.frontend import MountedFrontend
from app.plugin.http import HttpRegistry
from app.plugin.types import PluginState
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import zzzod_adapter
from zzzod_adapter.adapter import ZzzOdAdapter
from zzzod_adapter.config import ZzzOdConfig

PACKAGE = Path(zzzod_adapter.__file__).resolve().parent
SOURCE = Path(__file__).resolve().parents[1]
NAME = PACKAGE.name
PAGES = {"script", "user"}
BINDINGS = [
    ("script", "ZzzOd", "script"),
    ("setup", "ZzzOd", "script"),
    ("user", "ZzzOd", "user"),
]
LOCALES = ("zh-CN", "zh-TW", "en-US", "ja-JP", "de-DE", "sv-SE")
WAVE_2_MESSAGES = {
    "accountRequiredTip",
    "directTasksDesc",
    "oneDragonDesc",
    "openNativeConfigHint",
    "predefinedTeamsHint",
    "saveSettings",
    "sortTasksHint",
}


@pytest.fixture
async def editor_host(monkeypatch):
    scripts = ConfigCollection.build([ZzzOdConfig])
    await scripts.activate()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    monkeypatch.setitem(config_manager._collections, "ScriptConfig", scripts)

    registry = PluginRegistryCollection.build()
    await registry.activate()
    record_id = registry.add(
        PluginRecord,
        payload={"info": {"plugin_name": NAME, "state": PluginState.ENABLED}},
    )
    await registry.commit()
    record = registry[record_id]
    record._plugin_cls = ZzzOdAdapter
    record._plugin = ZzzOdAdapter()
    monkeypatch.setattr(Config, "plugin_registry", registry)
    monkeypatch.setattr(Plugin, "script_types", {record.uid: ZzzOdAdapter.decl})

    gate = CallGate()
    monkeypatch.setitem(Plugin._calls, record.uid, gate)
    frontend = MountedFrontend.load(PACKAGE, NAME, "ZzzOd", None, gate)
    assert frontend is not None
    assert frontend.diagnostics == []
    assert frontend.block_pages == frozenset()
    assert [
        (binding.surface, binding.scriptType, binding.page)
        for binding in frontend.bindings
    ] == BINDINGS

    app = FastAPI()
    app.include_router(plugin_router)
    http = HttpRegistry()
    monkeypatch.setattr(Plugin, "http", http)
    http.bind_app(app)
    http.mount(NAME, [], router=ZzzOdAdapter.api_router, frontend=frontend, gate=gate)
    app.include_router(scripts_router)
    return app, frontend


@pytest.mark.parametrize("page", sorted(PAGES))
async def test_built_panels_served_for_native_mount(editor_host, page):
    app, frontend = editor_host
    root = f"/api/plugin/{NAME}/ui/{frontend.revision}"
    page_info = frontend.pages[page]["web"]
    assert page_info.panelApi == 2
    assert page_info.entry == f"{page}.js"
    assert page_info.styles == [f"{page}.css"]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        js_resp = await client.get(f"{root}/{page}.js")
        assert js_resp.status_code == 200
        assert js_resp.headers["Content-Type"].startswith("text/javascript")
        assert js_resp.headers["X-Content-Type-Options"] == "nosniff"
        assert "__AUTO_MAS_PLUGIN_MODULE__" in js_resp.text
        assert "__AUTO_MAS_HOST__" in js_resp.text

        css_resp = await client.get(f"{root}/{page}.css")
        assert css_resp.status_code == 200
        assert css_resp.headers["Content-Type"].startswith("text/css")
        assert css_resp.headers["X-Content-Type-Options"] == "nosniff"


async def test_editor_surfaces_and_scoped_routes(editor_host, tmp_path, monkeypatch):
    app, frontend = editor_host
    monkeypatch.chdir(tmp_path)
    installation = tmp_path.with_name(f"{tmp_path.name}-installation")
    (installation / "src").mkdir(parents=True)
    (installation / "OneDragon-Launcher.exe").touch()
    script_uid, script = await Config.add_script(
        "ZzzOd", payload={"info": {"root_path": str(installation)}}
    )
    script_id = str(script_uid)
    script_editor = config_editor_context(script)
    assert script_editor.blocks is None
    assert script_editor.frontendSurfaces == {
        "script": frontend.surface_mount(name=NAME, page="script"),
        "setup": frontend.surface_mount(name=NAME, page="script"),
    }
    assert not script_editor.extraPages

    user_uid, user = await Config.add_user(script_id)
    user_id = str(user_uid)
    ui = config_editor_context(user)
    assert ui.blocks is None
    assert ui.frontendSurfaces == {
        "user": frontend.surface_mount(name=NAME, page="user")
    }
    assert not ui.extraPages
    assert [(pool.key, pool.kind) for pool in ui.backupTargets] == [
        ("mas", "user"),
        ("onedragon", "script"),
    ]
    assert "ScriptConfig" in user.info.supported_modes
    assert all(
        hint["field"] != "edit_native"
        for hint in user._get_ui_hints().get("action", [])
    )
    for pool in ui.backupTargets:
        assert (await Config.list_config_backups(script_id, user_id, pool.key))[
            "items"
        ] == []

    ids = {"scriptId": script_id, "userId": user_id}
    prefix = f"/api/plugin/{NAME}"
    headers = {
        "X-Plugin-Ui-Provider": NAME,
        "X-Plugin-Ui-Activation": frontend.activation_id,
        "X-Plugin-Ui-Page": "user",
    }
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        launchers = await client.get(
            f"{prefix}/zzzod/launchers",
            params={"scriptId": script_id},
            headers=headers,
        )
        assert launchers.status_code == launchers.json()["code"] == 200, launchers.text
        assert launchers.json()["original_available"] is True

        edit_script = await client.get(
            f"{prefix}/editor/script/{script_id}", headers=headers
        )
        assert edit_script.json() == {
            "rootPath": str(installation),
            "users": [{"value": user_id, "label": user.info.name}],
        }

        edit_user = await client.get(
            f"{prefix}/editor/user/{script_id}/{user_id}", headers=headers
        )
        assert edit_user.json() == {
            "rootPath": str(installation),
            "base": "independent",
        }

        user.one_dragon.app_list = '[{"app_id": "daily", "enabled": true}]'
        await user.commit()
        result = await client.post(
            "/api/scripts/user/update",
            json={**ids, "data": {"info": {"mode": "native"}}},
        )
        assert result.status_code == result.json()["code"] == 200, result.text
        assert user.info.if_quick_config is False
        assert user.one_dragon.app_list == "[]"
        assert (
            await client.get(
                f"{prefix}/editor/user/{script_id}/{user_id}", headers=headers
            )
        ).json()["base"] == "native"

        result = await client.post(
            "/api/scripts/update",
            headers={**headers, "X-Plugin-Ui-Page": "script"},
            json={"scriptId": script_id, "data": {"run": {"run_times_limit": 2}}},
        )
        assert result.status_code == result.json()["code"] == 200, result.text
        assert script.run.run_times_limit == 2

        result = await client.post(
            "/api/scripts/user/update",
            json={**ids, "data": {"info": {"mode": "independent"}}},
        )
        assert result.status_code == result.json()["code"] == 200, result.text
        result = await client.post(
            "/api/scripts/user/update",
            headers=headers,
            json={**ids, "data": {"game_options": {"game_region": "eu"}}},
        )
        assert result.status_code == result.json()["code"] == 200, result.text
        assert user.info.mode == "independent"
        assert user.game_options.game_region == "eu"
        assert "after_done" not in (await user.to_dict())["one_dragon"]

    assert not any(
        route.include_in_schema
        for route in ZzzOdAdapter.api_router.routes
        if route.path.startswith(f"{prefix}/editor/")
    )


async def test_install_directory_save(editor_host, tmp_path, monkeypatch):
    app, frontend = editor_host
    monkeypatch.chdir(tmp_path)
    script_id, script = await Config.add_script("ZzzOd")
    root = tmp_path.with_name(f"{tmp_path.name}-installation")
    (root / "src").mkdir(parents=True)
    headers = {
        "X-Plugin-Ui-Provider": NAME,
        "X-Plugin-Ui-Activation": frontend.activation_id,
        "X-Plugin-Ui-Page": "script",
    }
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=headers
    ) as client:

        async def save(path):
            response = await client.post(
                "/api/scripts/update",
                json={
                    "scriptId": str(script_id),
                    "data": {"info": {"root_path": str(path)}},
                },
            )
            assert response.status_code == 200
            return response.json()

        (root / "OneDragon-Launcher.exe").touch()
        assert (await save(root))["code"] == 200
        other = root / "other"
        (other / "src").mkdir(parents=True)
        rejected = await save(other)
        assert rejected["status"] == "error"
        assert "info.root_path" in rejected["fieldErrors"]
        assert script.info.root_path == root

        (other / "OneDragon-RuntimeLauncher.exe").touch()
        assert (await save(other))["code"] == 200
        assert script.info.root_path == other


async def test_panel_translations_use_plugin_namespace():
    manager = I18nManager(Config.resource_path / "i18n")
    manager.set_package_roots({NAME: PACKAGE})
    for locale in LOCALES:
        messages, _ = await manager.get_messages(locale)
        panel = messages["plugins"][NAME]["panel"]
        keys = WAVE_2_MESSAGES | {"slotsManage", "predefinedTeams", "quickImport"}
        assert all(panel[key] for key in keys)


def test_panel_locales_have_matching_keys():
    catalogs = [
        json.loads((PACKAGE / "i18n" / f"{locale}.json").read_text(encoding="utf-8"))
        for locale in LOCALES
    ]
    assert all(catalog.keys() == catalogs[0].keys() for catalog in catalogs[1:])


def test_panel_sources_use_host_dropdowns_and_translations():
    locale_import = re.compile(
        r"""\b(?:from\s*|import\s*\(?\s*)['"][^'"]*i18n/[^'"]+\.json['"]"""
    )
    select_tag = re.compile(r"""<a-select\b(?!-)(?:[^>"']|"[^"]*"|'[^']*')*>""")
    for path in (SOURCE / "frontend" / "src").rglob("*"):
        if path.suffix not in {".vue", ".ts"}:
            continue
        source = path.read_text(encoding="utf-8")
        assert not locale_import.search(source), path
        for select in select_tag.findall(source):
            assert 'v-bind="selectPopupProps"' in select, path


def test_built_panels_pass_static_ui_compliance():
    static_ui = pytest.importorskip("app.plugin.compliance.static_ui")
    files = {
        path.relative_to(PACKAGE).as_posix(): path.read_bytes()
        for path in (PACKAGE / "ui").rglob("*")
        if path.is_file()
    }
    assert (
        static_ui.check_ui_manifest_and_assets(
            files, "ui/manifest.json", prefix="", plugin_id=NAME
        )
        == []
    )


def _check_market_metadata(archive):
    [path] = [p for p in archive.namelist() if p.endswith(".dist-info/METADATA")]
    info = BytesParser().parsebytes(archive.read(path))
    for item in info.get_all("Project-URL", []):
        _, url = item.split(",", 1)
        parsed = urlsplit(url.strip())
        assert parsed.scheme in {"https", "http"} and parsed.netloc
    body = info.get_payload(decode=True).decode("utf-8")
    match = re.match(r"^\s*<!--\s*auto-mas:i18n\s+(.*?)\s*-->", body, re.DOTALL)
    assert match, "wheel 缺少插件市场多语言展示声明"
    display = json.loads(match[1])
    for locale in ("zh_CN", "en", "ja"):
        for field in ("display_name_i18n", "description_i18n"):
            value = display[field].get(locale)
            assert isinstance(value, str) and value.strip(), (field, locale)
        tags = display["tags_i18n"].get(locale)
        assert (
            isinstance(tags, list)
            and tags
            and all(isinstance(tag, str) and tag.strip() for tag in tags)
        ), locale


def test_wheel_contains_ui_and_locales(tmp_path, monkeypatch):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        [wheel] = (SOURCE / "dist").glob("*.whl")
        assert not PACKAGE.is_relative_to(SOURCE / "src")
    else:
        from setuptools.build_meta import build_wheel

        sources = tmp_path / "sources"
        sources.mkdir()
        for filename in ("pyproject.toml", "README.md", "LICENSE"):
            copy2(SOURCE / filename, sources)
        copytree(PACKAGE, sources / "src" / NAME)
        monkeypatch.chdir(sources)
        metadata = tomllib.loads(
            (sources / "pyproject.toml").read_text(encoding="utf-8")
        )
        assert f"auto-mas-id:{NAME}" in metadata["project"]["keywords"]
        wheel = tmp_path / build_wheel(str(tmp_path))
    with ZipFile(wheel) as archive:
        _check_market_metadata(archive)
        paths = {
            *(
                f"{NAME}/ui/{entry}"
                for entry in (
                    "manifest.json",
                    "script.js",
                    "script.css",
                    "user.js",
                    "user.css",
                )
            ),
            *(f"{NAME}/i18n/{locale}.json" for locale in LOCALES),
        }
        assets = {
            path.relative_to(PACKAGE.parent).as_posix()
            for folder in ("ui", "i18n")
            for path in (PACKAGE / folder).rglob("*")
            if path.is_file()
        }
        assert paths <= assets <= set(archive.namelist())
        assert not any(
            path.startswith(f"{NAME}/ui/slot-manage.") for path in archive.namelist()
        )
        for path in assets:
            assert archive.read(path) == (PACKAGE.parent / path).read_bytes()


@pytest.mark.parametrize("locale", LOCALES)
async def test_all_builtin_task_editor_text_resolves_in_host_catalog(locale):
    from zzzod_adapter.tools.app_options import TASK_APP_FIELDS

    manager = I18nManager(Config.resource_path / "i18n")
    manager.set_package_roots({NAME: PACKAGE})
    messages, _ = await manager.get_messages(locale)
    catalog = messages["plugins"][NAME]["panel"]["taskMetadata"]
    for fields in TASK_APP_FIELDS.values():
        for field in fields:
            for item in (field, *field.get("columns", [])):
                for text in [
                    item["title"],
                    *(o["label"] for o in item.get("options", [])),
                ]:
                    resolved = catalog
                    for part in str(text).split("."):
                        resolved = resolved[part]
                    assert isinstance(resolved, str) and resolved.strip(), (
                        locale,
                        text,
                    )
                    if locale == "en-US" and re.search(r"[\u3400-\u9fff]", str(text)):
                        assert resolved != text, text


def test_builtin_and_user_named_options_keep_separate_provenance(tmp_path, monkeypatch):
    from zzzod_adapter.api import ZzzOdAppConfigFieldOut
    from zzzod_adapter.tools import compendium, resolve_field_options

    user_option = {"label": "随机", "value": "my-agent"}
    monkeypatch.setattr(compendium, "agent_names", lambda _: [user_option])
    meta = {"source": "agent_names", "options": [{"label": "随机", "value": "随机"}]}
    options = resolve_field_options(tmp_path, meta, for_panel=True)
    out = ZzzOdAppConfigFieldOut(field="agent", title="代理人", options=options)
    assert [(o.builtin, o.value) for o in out.options] == [
        (True, "随机"),
        (False, "my-agent"),
    ]
    assert resolve_field_options(tmp_path, meta) == [meta["options"][0], user_option]
