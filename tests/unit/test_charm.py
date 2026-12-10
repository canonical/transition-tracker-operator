# Copyright 2025 Canonical
# See LICENSE file for licensing details.

"""Unit tests for the charm.

These tests only cover those methods that do not require internet access,
and do not attempt to manipulate the underlying machine.
"""

import json
from pathlib import Path
from subprocess import CalledProcessError
from unittest.mock import PropertyMock, patch

import pytest
from charmlibs.apt import PackageError, PackageNotFoundError
from ops.testing import (
    ActiveStatus,
    Address,
    BindAddress,
    BlockedStatus,
    Context,
    Network,
    Relation,
    State,
    SubordinateRelation,
    TCPPort,
)

from charm import UbuntuTransitionCharm


@pytest.fixture
def ctx():
    return Context(UbuntuTransitionCharm)


@pytest.fixture
def base_state(ctx):
    return State(leader=True)


@patch("charm.Transition.install")
@patch("charm.Transition.setup_systemd_units")
def test_install_success(systemd_mock, install_mock, ctx, base_state):
    install_mock.return_value = True
    systemd_mock.return_value = True
    out = ctx.run(ctx.on.install(), base_state)
    assert out.unit_status == ActiveStatus()
    assert install_mock.called


@patch("charm.Transition.install")
@pytest.mark.parametrize(
    "exception",
    [
        PackageError,
        PackageNotFoundError,
        CalledProcessError(1, "foo"),
    ],
)
def test_install_failure(mock, exception, ctx, base_state):
    mock.side_effect = exception
    out = ctx.run(ctx.on.install(), base_state)
    assert out.unit_status == BlockedStatus(
        "Failed to set up the environment. Check `juju debug-log` for details."
    )


@patch("charm.Transition.install")
@patch("charm.Transition.setup_systemd_units")
def test_upgrade_success(systemd_mock, install_mock, ctx, base_state):
    install_mock.return_value = True
    systemd_mock.return_value = True
    out = ctx.run(ctx.on.upgrade_charm(), base_state)
    assert out.unit_status == ActiveStatus()
    assert install_mock.called


@patch("charm.Transition.install")
@pytest.mark.parametrize(
    "exception",
    [
        PackageError,
        PackageNotFoundError,
        CalledProcessError(1, "foo"),
    ],
)
def test_upgrade_failure(install_mock, exception, ctx, base_state):
    install_mock.side_effect = exception
    out = ctx.run(ctx.on.upgrade_charm(), base_state)
    assert out.unit_status == BlockedStatus(
        "Failed to set up the environment. Check `juju debug-log` for details."
    )


@patch("charm.Transition.configure")
def test_config_changed(configure_mock, ctx, base_state):
    out = ctx.run(ctx.on.config_changed(), base_state)
    assert out.unit_status == ActiveStatus("")
    assert configure_mock.called


@patch("charm.Transition.configure")
def test_config_changed_failed_bad_config(configure_mock, ctx, base_state):
    configure_mock.side_effect = ValueError
    out = ctx.run(ctx.on.config_changed(), base_state)
    assert out.unit_status == BlockedStatus(
        "Invalid configuration. Check `juju debug-log` for details."
    )


@patch("charm.Transition.start")
def test_start_success(start_mock, ctx, base_state):
    out = ctx.run(ctx.on.start(), base_state)
    assert out.unit_status == ActiveStatus("Generating transitions report")
    assert start_mock.called
    assert out.opened_ports == {TCPPort(port=80, protocol="tcp")}


@patch("charm.Transition.start")
@pytest.mark.parametrize("exception", [CalledProcessError(1, "foo")])
def test_start_failure(start_mock, exception, ctx, base_state):
    start_mock.side_effect = exception
    out = ctx.run(ctx.on.start(), base_state)
    assert out.unit_status == BlockedStatus(
        "Failed to start services. Check `juju debug-log` for details."
    )
    assert out.opened_ports == frozenset()


@patch("charm.Transition.refresh_report")
def test_transition_refresh_success(refresh_report_mock, ctx, base_state):
    out = ctx.run(ctx.on.action("refresh"), base_state)
    assert ctx.action_logs == ["Refreshing the report"]
    assert out.unit_status == ActiveStatus()
    assert refresh_report_mock.called


@patch("charm.Transition.updating", new_callable=PropertyMock)
def test_transition_update_status_active(updating_mock, ctx, base_state):
    updating_mock.return_value = True
    out = ctx.run(ctx.on.update_status(), base_state)
    assert out.unit_status == ActiveStatus("Generating transitions report")
    assert updating_mock.called


@patch("charm.Transition.updating", new_callable=PropertyMock)
def test_transition_update_status_waiting(updating_mock, ctx, base_state):
    updating_mock.return_value = False
    out = ctx.run(ctx.on.update_status(), base_state)
    assert out.unit_status == ActiveStatus()
    assert updating_mock.called


@patch("charm.Transition.refresh_report")
def test_transition_refresh_failure(refresh_report_mock, ctx, base_state):
    refresh_report_mock.side_effect = CalledProcessError(1, "refresh")
    out = ctx.run(ctx.on.action("refresh"), base_state)
    assert out.unit_status == ActiveStatus(
        "Failed to refresh the report. Check `juju debug-log` for details."
    )


@patch("charm.Transition.configure")
@patch("charm.socket.getfqdn")
@patch("ops.model.Model.get_binding")
def test_get_external_url_fqdn_fallback(get_binding_mock, getfqdn_mock, configure_mock, ctx):
    """Test that FQDN is used when no juju-info binding and no ingress."""
    get_binding_mock.return_value = None
    getfqdn_mock.return_value = "test-host.example.com"
    state = State(leader=True)
    out = ctx.run(ctx.on.config_changed(), state)
    assert out.unit_status == ActiveStatus()
    configure_mock.assert_called_once_with("http://test-host.example.com:80")


@patch("charm.Transition.configure")
def test_get_external_url_juju_info_binding(configure_mock, ctx):
    """Test that unit IP is used when juju-info binding exists."""
    state = State(
        leader=True,
        networks={
            Network(
                "juju-info",
                bind_addresses=[BindAddress(addresses=[Address("192.168.1.10")])],
            ),
        },
    )
    out = ctx.run(ctx.on.config_changed(), state)
    assert out.unit_status == ActiveStatus()
    configure_mock.assert_called_once_with("http://192.168.1.10:80")


@patch("charm.Transition.configure")
def test_get_external_url_ingress_url(configure_mock, ctx):
    """Test that ingress URL takes priority when available."""
    ingress_relation = Relation(
        endpoint="ingress",
        interface="ingress",
        remote_app_name="traefik",
        remote_app_data={"ingress": '{"url": "https://ingress.example.com/"}'},
    )
    state = State(
        leader=True,
        networks={
            Network(
                "juju-info",
                bind_addresses=[BindAddress(addresses=[Address("192.168.1.10")])],
            ),
        },
        relations={ingress_relation},
    )
    out = ctx.run(ctx.on.config_changed(), state)
    assert out.unit_status == ActiveStatus()
    configure_mock.assert_called_once_with("https://ingress.example.com/")


def test_cos_agent_relation_publishes_unit_data(ctx):
    """Test that the charm publishes its COS data to the related collector."""
    cos_agent_relation = SubordinateRelation(
        endpoint="cos-agent",
        interface="cos_agent",
        remote_app_name="opentelemetry-collector",
    )
    state = State(leader=True, relations={cos_agent_relation})
    out = ctx.run(ctx.on.relation_joined(cos_agent_relation), state)
    unit_data = out.get_relation(cos_agent_relation.id).local_unit_data
    cos_config = json.loads(unit_data["config"])
    [scrape_job] = cos_config["metrics_scrape_jobs"]
    assert scrape_job["static_configs"] == [{"targets": ["localhost:9180"]}]
    assert scrape_job["metrics_path"] == "/metrics"
    alert_names = {
        rule["alert"]
        for group in cos_config["metrics_alert_rules"]["groups"]
        for rule in group["rules"]
    }
    assert "TransitionTrackerReportFailed" in alert_names
    assert len(cos_config["dashboards"]) == 1


def test_charm_tracing_relation_requests_otlp_http(ctx):
    """Test that the charm asks the tracing provider for an OTLP HTTP endpoint."""
    tracing_relation = Relation(endpoint="charm-tracing", interface="tracing")
    state = State(leader=True, relations={tracing_relation})
    out = ctx.run(ctx.on.relation_created(tracing_relation), state)
    app_data = out.get_relation(tracing_relation.id).local_app_data
    assert json.loads(app_data["receivers"]) == ["otlp_http"]


def test_dashboard_span_metrics_select_charm_handlers():
    """Test that the span metrics panels select the handler spans of this charm class."""
    dashboard_path = Path(__file__).parents[2] / "src/grafana_dashboards/transition-tracker.json"
    dashboard = json.loads(dashboard_path.read_text())
    exprs = [
        target["expr"]
        for panel in dashboard["panels"]
        for target in panel.get("targets", [])
        if "traces_spanmetrics" in target["expr"]
    ]
    assert exprs
    for expr in exprs:
        assert f'span_name=~".+: {UbuntuTransitionCharm.__name__}"' in expr
