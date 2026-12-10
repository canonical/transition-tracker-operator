# Copyright 2025 Canonical
# See LICENSE file for licensing details.

import os
import subprocess
import time
from pathlib import Path
from unittest.mock import call, patch

import pytest

from transition import (
    FAVICON_PATH,
    LOGROTATE_CONFIG_PATH,
    NGINX_SITE_CONFIG_PATH,
    RSYSLOG_CONFIG_PATH,
    Transition,
)

METRICS_SCRIPT = Path(__file__).parents[2] / "src" / "script" / "transition-metrics"


@patch("transition.systemd.service_restart")
@patch("transition.systemd.service_reload")
@patch("transition.METRICS_FILE")
@patch("transition.os.makedirs")
@patch("transition.Path.unlink")
@patch("transition.shutil.copy")
@patch.object(Transition, "_install_packages")
@patch("transition.SRVDIR")
def test_install_updates_charm_files_on_upgrade(
    srvdir_mock,
    install_packages_mock,
    copy_mock,
    unlink_mock,
    makedirs_mock,
    metrics_file_mock,
    service_reload_mock,
    service_restart_mock,
):
    srvdir_mock.is_dir.return_value = True

    Transition().install()

    install_packages_mock.assert_called_once_with()
    srvdir_mock.is_dir.assert_called_once_with()
    copy_mock.assert_any_call("src/script/syncmirror", "/usr/bin")
    copy_mock.assert_any_call("src/script/transition-metrics", "/usr/bin")
    copy_mock.assert_any_call("src/nginx/transition.conf", NGINX_SITE_CONFIG_PATH)
    copy_mock.assert_any_call("src/favicon.ico", FAVICON_PATH)
    copy_mock.assert_any_call("src/rsyslog/30-ubuntu-transition-tracker.conf", RSYSLOG_CONFIG_PATH)
    copy_mock.assert_any_call("src/logrotate/ubuntu-transition-tracker", LOGROTATE_CONFIG_PATH)
    unlink_mock.assert_called_once_with(missing_ok=True)
    metrics_file_mock.touch.assert_called_once_with(exist_ok=True)
    service_reload_mock.assert_called_once_with("nginx", restart_on_failure=True)
    service_restart_mock.assert_called_once_with("rsyslog")


@patch("transition.systemd")
@patch("transition.Path.write_text")
@patch("transition.Path.mkdir")
def test_setup_systemd_units_reloads_systemd_before_enabling_timer(
    mkdir_mock, write_text_mock, systemd_mock
):
    Transition().setup_systemd_units()

    service_txt = write_text_mock.call_args_list[0].args[0]
    assert "ExecStopPost=transition-metrics stop" in service_txt
    assert "ExecStart=transition-metrics step report " in service_txt
    assert systemd_mock.mock_calls == [
        call.daemon_reload(),
        call.service_enable("--now", "ubuntu-transition-tracker.timer"),
    ]


def _run_metrics_script(state_dir, *args, service_result=None):
    env = {**os.environ, "STATE_DIRECTORY": str(state_dir)}
    if service_result is not None:
        env["SERVICE_RESULT"] = service_result
    return subprocess.run(
        [METRICS_SCRIPT, *args], env=env, capture_output=True, text=True, check=False
    )


def _read_metrics(state_dir):
    lines = (state_dir / "metrics").read_text().splitlines()
    return {
        name: float(value)
        for name, value in (line.split() for line in lines if not line.startswith("#"))
    }


def test_metrics_script_records_successful_run(tmp_path):
    _run_metrics_script(tmp_path, "start")
    # Pretend the run started 100 seconds ago.
    (tmp_path / "run-start").write_text(f"{int(time.time()) - 100}\n")

    _run_metrics_script(tmp_path, "stop", service_result="success")

    metrics = _read_metrics(tmp_path)
    assert metrics["transition_tracker_last_run_success"] == 1
    assert metrics["transition_tracker_last_run_duration_seconds"] >= 100
    assert (
        metrics["transition_tracker_last_success_timestamp_seconds"]
        == metrics["transition_tracker_last_run_timestamp_seconds"]
    )


def test_metrics_script_failed_run_without_previous_success(tmp_path):
    _run_metrics_script(tmp_path, "start")
    _run_metrics_script(tmp_path, "stop", service_result="exit-code")

    metrics = _read_metrics(tmp_path)
    assert metrics["transition_tracker_last_run_success"] == 0
    assert "transition_tracker_last_success_timestamp_seconds" not in metrics


def test_metrics_script_failed_run_keeps_last_success(tmp_path):
    _run_metrics_script(tmp_path, "start")
    _run_metrics_script(tmp_path, "stop", service_result="success")
    last_success = _read_metrics(tmp_path)["transition_tracker_last_success_timestamp_seconds"]

    _run_metrics_script(tmp_path, "start")
    _run_metrics_script(tmp_path, "stop", service_result="exit-code")

    metrics = _read_metrics(tmp_path)
    assert metrics["transition_tracker_last_run_success"] == 0
    assert metrics["transition_tracker_last_success_timestamp_seconds"] == last_success


def test_metrics_script_records_step_durations(tmp_path):
    _run_metrics_script(tmp_path, "start")
    failed = _run_metrics_script(tmp_path, "step", "syncmirror", "sh", "-c", "exit 3")
    succeeded = _run_metrics_script(tmp_path, "step", "report", "true")
    _run_metrics_script(tmp_path, "stop", service_result="exit-code")

    assert failed.returncode == 3
    assert succeeded.returncode == 0
    metrics = _read_metrics(tmp_path)
    assert 'transition_tracker_last_run_step_duration_seconds{step="syncmirror"}' in metrics
    assert 'transition_tracker_last_run_step_duration_seconds{step="report"}' in metrics


def test_metrics_script_forgets_steps_of_previous_runs(tmp_path):
    _run_metrics_script(tmp_path, "start")
    _run_metrics_script(tmp_path, "step", "report", "true")
    _run_metrics_script(tmp_path, "stop", service_result="success")

    _run_metrics_script(tmp_path, "start")
    _run_metrics_script(tmp_path, "stop", service_result="exit-code")

    assert not any("step_duration" in name for name in _read_metrics(tmp_path))


@pytest.mark.parametrize(
    "args", [(), ("bogus",), ("step",), ("step", "report"), ("step", "Bad-Name", "true")]
)
def test_metrics_script_rejects_unknown_command(tmp_path, args):
    result = _run_metrics_script(tmp_path, *args)

    assert result.returncode == 1
    assert not (tmp_path / "metrics").exists()
