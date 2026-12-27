"""Resource acquisition failure is recorded through the leased history session."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from zzzod_adapter import expander as module


@pytest.mark.asyncio
async def test_group_resource_failure_uses_history_session(monkeypatch):
    expander = object.__new__(module.ZzzOdExpander)
    expander.device = None
    user = SimpleNamespace(
        uid=uuid4(), info=SimpleNamespace(name="account"), status="等待"
    )
    expander.script_info = SimpleNamespace(
        current=SimpleNamespace(index=None, log=""),
        info=SimpleNamespace(name="script"),
        commit=AsyncMock(),
    )
    expander.task_info = SimpleNamespace(uid=uuid4())
    from zzzod_adapter import history

    monkeypatch.setattr(history, "is_worker", lambda: True)
    expander.history = SimpleNamespace(save_user_history=AsyncMock())

    async def state(user, *, status, reason):
        user.status = status

    expander.record_user_state = state
    config = SimpleNamespace(game=SimpleNamespace(game_id="independent"))
    monkeypatch.setattr(
        module,
        "acquire_configured_device",
        AsyncMock(side_effect=RuntimeError("resource unavailable")),
    )
    await expander._run_bound_group([(user, config)])
    save = expander.history.save_user_history
    save.assert_awaited_once()
    args, kwargs = save.call_args
    assert args[0][0].status == "error"
    assert "resource unavailable" in args[0][0].message
    assert kwargs["user"] is user
    assert kwargs["collect_attachments"] is False


@pytest.mark.asyncio
async def test_batch_resolves_remote_devices_before_grouping(monkeypatch):
    expander = object.__new__(module.ZzzOdExpander)
    expander.device = None
    expander.script_info = SimpleNamespace(_plugin_has_admitted_user=None)
    entries = {
        key: SimpleNamespace(
            game=SimpleNamespace(game_id="-", device_id="-", unavailable_reason="")
        )
        for key in ("a", "b", "c", "unavailable")
    }

    @asynccontextmanager
    async def locked(users):
        yield tuple((user, entries[user]) for user in users)

    active = set()

    @asynccontextmanager
    async def mounted(user):
        assert not active
        if user == "unavailable":
            raise module.SessionUnavailable("设备不可用")
        active.add(user)
        entries[user].game.game_id = "client"
        entries[user].game.device_id = "second" if user == "b" else "first"
        try:
            yield
        finally:
            active.remove(user)

    groups = []

    async def dispatch(participants):
        assert active == {participants[0][0]}
        groups.append([user for user, _ in participants])

    monkeypatch.setattr(expander, "lock_user_group", locked)
    monkeypatch.setattr(expander, "_run_bound_group", dispatch)
    expander.account_game_scope = mounted
    expander.record_user_state = AsyncMock()
    await expander._run_group(tuple(entries))
    assert groups == [["a", "c"], ["b"]]
    assert not active
    expander.record_user_state.assert_awaited_once_with(
        "unavailable", status="异常", reason="设备不可用"
    )


@pytest.mark.parametrize("worker", [False, True])
async def test_group_resource_failure_records_each_participant_once(
    monkeypatch, worker
):
    from app.execution_session.errors import SessionUnsupported

    from zzzod_adapter import history

    expander = object.__new__(module.ZzzOdExpander)
    expander.device = None
    expander.script_info = SimpleNamespace(
        _plugin_has_admitted_user=None,
        current=SimpleNamespace(index=None, log=""),
        info=SimpleNamespace(name="script"),
        commit=AsyncMock(),
    )
    expander.task_info = SimpleNamespace(uid=uuid4())
    users = tuple(
        SimpleNamespace(uid=uuid4(), info=SimpleNamespace(name=name), status="等待")
        for name in ("a", "b")
    )
    config = SimpleNamespace(
        game=SimpleNamespace(game_id="client", device_id="same", unavailable_reason="")
    )
    saved = []
    calls = []

    @asynccontextmanager
    async def locked(participants):
        yield tuple((user, config) for user in participants)

    @asynccontextmanager
    async def mounted(user):
        calls.append(user.info.name)
        if len(calls) == 3:
            saved.append(user.info.name)
            raise SessionUnsupported("设备不可用")
        yield

    async def state(user, *, status, reason):
        user.status = status

    async def save(record):
        assert record.status == "error" and "设备不可用" in record.message
        saved.append(record.username)

    async def save_remote(records, *, user, **kwargs):
        assert user is users[1]
        await save(records[0])

    expander.lock_user_group = locked
    expander.account_game_scope = mounted if worker else None
    expander.record_user_state = state
    expander.history = SimpleNamespace(save_user_history=save_remote)
    monkeypatch.setattr(history, "is_worker", lambda: worker)
    monkeypatch.setattr(history.History, "record", save)
    monkeypatch.setattr(
        module,
        "acquire_configured_device",
        AsyncMock(side_effect=RuntimeError("设备不可用")),
    )
    await expander._run_group(users)
    assert calls == (["a", "b", "a"] if worker else [])
    assert saved == ["a", "b"]
    assert all(user.status == "异常" for user in users)


@pytest.mark.parametrize("different", [None, "game", "device", "expect"])
@pytest.mark.asyncio
async def test_batch_explicit_client_and_inherited_binding(monkeypatch, different):
    """显式绑定同一客户端时与继承账号共用一轮，不重复预约或释放父设备。"""
    game_id, device_id = uuid4(), uuid4()
    parent = SimpleNamespace(
        game_id=game_id, device_id=device_id, expect=None, unavailable_reason=""
    )
    explicit = SimpleNamespace(
        game_id=uuid4() if different == "game" else game_id,
        device_id=uuid4() if different == "device" else device_id,
        expect="other" if different == "expect" else None,
        unavailable_reason="",
    )
    inherited = SimpleNamespace(game_id="@parent", device_id="-", unavailable_reason="")
    users = tuple(
        SimpleNamespace(uid=uuid4(), info=SimpleNamespace(name=name), status="等待")
        for name in ("explicit", "inherited")
    )
    expander = object.__new__(module.ZzzOdExpander)
    expander.device = SimpleNamespace(
        control=SimpleNamespace(config=SimpleNamespace(uid=game_id)),
        device_uid=device_id,
    )
    expander.script_config = SimpleNamespace(game=parent)
    expander.script_info = SimpleNamespace(
        _plugin_has_admitted_user=None,
        current=SimpleNamespace(index=None),
        info=SimpleNamespace(name="script"),
        commit=AsyncMock(),
    )
    expander.task_info = SimpleNamespace(uid=uuid4())
    mounted = []

    @asynccontextmanager
    async def locked(participants):
        yield tuple(
            (user, SimpleNamespace(game=binding))
            for user, binding in zip(participants, (explicit, inherited), strict=True)
        )

    @asynccontextmanager
    async def mount(user):
        mounted.append(user)
        yield

    separate = object()
    acquire = AsyncMock(return_value=(None, separate))
    monkeypatch.setattr(module, "acquire_configured_device", acquire)
    monkeypatch.setattr(
        module,
        "ZzzOdAutoProxyWorker",
        lambda *args, device, participants: (device, participants),
    )
    batches = []

    async def spawn(batch):
        batches.append(batch)
        for user in batch[1]:
            user.status = "完成"

    expander.lock_user_group = locked
    expander.account_game_scope = mount
    expander.spawn = spawn
    await expander._run_group(users)
    if different:
        assert batches == [(separate, users[:1]), (expander.device, users[1:])]
        acquire.assert_awaited_once()
    else:
        assert batches == [(expander.device, users)]
        assert not mounted
        acquire.assert_not_awaited()
    assert explicit.game_id != "@parent"
