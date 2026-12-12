"""The beat heartbeat is a deployment-global liveness signal: one beat process serves
the whole deployment, so the key lives in the shared Redis namespace. Both ends must
work without a tenant context — in multi-tenant mode there is no current tenant in the
watchdog process at all, which used to crash-loop it with "Tenant ID is not set"."""

from unittest.mock import MagicMock

import pytest

import onyx.background.celery.tasks.shared.tasks as shared_tasks
import onyx.utils.supervisord_watchdog as watchdog
from onyx.background.celery.tasks.beat_schedule import (
    beat_cloud_tasks,
    tasks_to_schedule,
)
from onyx.configs.constants import ONYX_CELERY_BEAT_HEARTBEAT_KEY, OnyxCeleryTask
from onyx.utils.supervisord_watchdog import main as watchdog_main
from shared_configs.configs import MULTI_TENANT


def test_heartbeat_writes_shared_key_without_tenant_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No tenant context is set on purpose: if the task ever goes back to a
    # tenant-scoped client, get_current_tenant_id raises here exactly as it did
    # in the production watchdog.
    client = MagicMock()
    factory = MagicMock(return_value=client)
    monkeypatch.setattr(shared_tasks, "get_shared_redis_client", factory)

    shared_tasks.celery_beat_heartbeat.run()

    factory.assert_called_once_with()
    client.set.assert_called_once_with(ONYX_CELERY_BEAT_HEARTBEAT_KEY, 1, ex=600)


def test_watchdog_reads_shared_key_without_tenant_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MagicMock()
    client.exists.return_value = 1
    factory = MagicMock(return_value=client)
    monkeypatch.setattr(watchdog, "get_shared_redis_client", factory)

    # Let the first check run, then break the infinite loop through the
    # KeyboardInterrupt the loop already handles as a clean exit.
    sleeps = 0

    def fake_sleep(_seconds: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps > 1:
            raise KeyboardInterrupt

    monkeypatch.setattr(watchdog.time, "sleep", fake_sleep)

    watchdog_main(ONYX_CELERY_BEAT_HEARTBEAT_KEY, "celery_beat", "/conf")

    factory.assert_called_once_with()
    client.exists.assert_called_once_with(ONYX_CELERY_BEAT_HEARTBEAT_KEY)


def test_heartbeat_is_scheduled_once_in_the_list_matching_the_mode() -> None:
    heartbeat_in_cloud = [
        task
        for task in beat_cloud_tasks
        if task["task"] == OnyxCeleryTask.CELERY_BEAT_HEARTBEAT
    ]
    heartbeat_in_self_hosted = [
        task
        for task in tasks_to_schedule
        if task["task"] == OnyxCeleryTask.CELERY_BEAT_HEARTBEAT
    ]

    assert len(heartbeat_in_cloud) + len(heartbeat_in_self_hosted) == 1
    if MULTI_TENANT:
        assert len(heartbeat_in_cloud) == 1
    else:
        assert len(heartbeat_in_self_hosted) == 1
