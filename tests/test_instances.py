from pathlib import Path
from unittest.mock import Mock, call, patch

import pytest

from stand.config import load_config
from stand.instances import EMPTY, InstanceManager, render_targets, write_targets


@pytest.mark.parametrize("balancing", ["round_robin", "least_conn"])
def test_targets(balancing: str) -> None:
    assert render_targets(set(), balancing) == EMPTY
    targets = {"vkr-target-10", "vkr-target-2"}
    prefix = "least_conn;\n" if balancing == "least_conn" else ""
    assert render_targets(targets, balancing) == (
        prefix + "server vkr-target-2:8000;\nserver vkr-target-10:8000;\n"
    )


@pytest.fixture
def manager(tmp_path: Path) -> InstanceManager:
    client = Mock()
    client.containers.list.return_value = []
    return InstanceManager(
        client, load_config(), tmp_path / "events.jsonl", tmp_path / "targets.conf"
    )


def test_failed_reload_restores_file(manager: InstanceManager) -> None:
    write_targets(manager.upstream, EMPTY)
    nginx = manager.client.containers.get.return_value
    nginx.exec_run.side_effect = [Mock(exit_code=0), Mock(exit_code=1, output=b"reload failed")]
    with pytest.raises(RuntimeError, match="reload failed"):
        manager.register("vkr-target-1")
    assert manager.upstream.read_text() == EMPTY
    assert not manager.events.exists()


def test_registration_delay(manager: InstanceManager) -> None:
    actions = Mock()
    actions.start.return_value = "vkr-target-1"
    with (
        patch.object(manager, "ensure_nginx"),
        patch.object(manager, "start_instance", actions.start),
        patch.object(manager, "wait_ready", actions.ready),
        patch.object(manager, "register", actions.register),
        patch("stand.instances.time.sleep", actions.sleep),
    ):
        manager.set_count(1, register_delay_s=3)
    assert actions.mock_calls == [
        call.start(),
        call.ready("vkr-target-1"),
        call.sleep(3),
        call.register("vkr-target-1"),
    ]


def test_reuse_first_free_number(manager: InstanceManager) -> None:
    existing = [Mock(), Mock()]
    existing[0].name, existing[1].name = "vkr-target-1", "vkr-target-3"
    manager.client.containers.list.return_value = existing
    assert manager.start_instance() == "vkr-target-2"
    options = manager.client.containers.create.call_args.kwargs
    assert options["labels"] == {"vkr.role": "target"}
    assert options["network"] == "vkr_net"
    assert options["nano_cpus"] == round(manager.config.target.cpu_limit * 1e9)


@pytest.mark.parametrize("n", [0, -1, 7])
def test_limits(manager: InstanceManager, n: int) -> None:
    with pytest.raises(ValueError):
        manager.set_count(n)
    assert not manager.client.mock_calls


def test_unready_target_is_removed(manager: InstanceManager) -> None:
    with (
        patch.object(manager, "ensure_nginx"),
        patch.object(manager, "start_instance", return_value="vkr-target-1"),
        patch.object(manager, "wait_ready", side_effect=TimeoutError),
        patch.object(manager, "register") as register,
        patch.object(manager, "stop_instance") as stop,
        pytest.raises(TimeoutError),
    ):
        manager.set_count(1)
    register.assert_not_called()
    stop.assert_called_once_with("vkr-target-1")


def test_reset_without_nginx(manager: InstanceManager) -> None:
    stopped = Mock(status="exited")
    stopped.name = "vkr-target-2"
    manager.client.containers.list.side_effect = [[stopped], [], []]
    write_targets(manager.upstream, "server vkr-target-1:8000;\n")
    with (
        patch.object(manager, "nginx_status", return_value="absent"),
        patch("stand.instances.time.sleep"),
    ):
        manager.reset()
    stopped.remove.assert_called_once()
    assert manager.upstream.read_text() == EMPTY
