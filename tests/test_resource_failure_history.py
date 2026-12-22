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
    expander.script_info = SimpleNamespace(_plugin_has_admitted_user=None)
    expander.script_config = SimpleNamespace(game_options=SimpleNamespace(enabled=True))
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

    monkeypatch.setattr(expander, "_lock_accounts", locked)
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
    expander.script_info = SimpleNamespace(
        _plugin_has_admitted_user=None,
        current=SimpleNamespace(index=None, log=""),
        info=SimpleNamespace(name="script"),
        commit=AsyncMock(),
    )
    expander.script_config = SimpleNamespace(game_options=SimpleNamespace(enabled=True))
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

    expander._lock_accounts = locked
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
