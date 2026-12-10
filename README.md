# Ubuntu Transition Tracker Operator


**Ubuntu Transition Tracker Operator** is a [charm](https://juju.is/charms-architecture) for deploying an Ubuntu transition tracker environment.

The Ubuntu Transition Tracker generates a summary page about all the known transitions in the devel series of the Ubuntu archive.

This repository contains the code for the charm, the application is coming from the `ben` package and the [configs repository](https://git.launchpad.net/~ubuntu-transition-trackers/ubuntu-transition-tracker/+git/configs).

## Basic usage

Assuming you have access to a bootstrapped [Juju](https://juju.is) controller, you can deploy the charm with:

```bash
❯ juju deploy ubuntu-transition-tracker
```

Once the charm is deployed, you can check the status with Juju status:

```bash
❯ juju status
Model        Controller  Cloud/Region         Version  SLA          Timestamp
welcome-lxd  lxd         localhost/localhost  3.6.7    unsupported  13:29:50+02:00

App       Version  Status  Scale  Charm             Channel  Rev  Exposed  Message
transition-tracker           active      1  ubuntu-transition-tracker             0  no

Unit          Workload  Agent  Machine  Public address  Ports  Message
transition-tracker/0*  active    idle    1       10.142.46.109

Machine  State    Address        Inst id         Base          AZ  Message
1        started  10.142.46.109  juju-fd4fe1-1   ubuntu@24.04      Running
```

On first start up, the charm will install the application and install a systemd timer unit to trigger tracker updates on a regular basis.

To refresh the report, you can use the provided Juju [Action](https://documentation.ubuntu.com/juju/3.6/howto/manage-actions/):

```bash
❯ juju run ubuntu-transition-tracker/0 refresh
```

## Integrating with an ingress / proxy

The charm supports integrations with ingress/proxy services using the `ingress` relation. To test this:

```bash
# Deploy the charms
❯ juju deploy ubuntu-transition-tracker
❯ juju deploy haproxy --channel 2.8/edge --config external-hostname=transitions.internal
❯ juju deploy self-signed-certificates --channel 1/edge

# Create integrations
❯ juju integrate ubuntu-transition-tracker haproxy
❯ juju integrate haproxy:certificates self-signed-certificates:certificates

# Test the proxy integration
❯ curl -k -H "Host: transitions.internal" https://<haproxy-ip>/<model-name>-ubuntu-transition-tracker
```

## Integrating with COS

The charm provides a `cos-agent` endpoint for the
[Canonical Observability Stack](https://canonical.com/observability). Relate it to the
`opentelemetry-collector` subordinate, which collects the machine metrics and logs and
forwards them to COS:

```bash
❯ juju deploy opentelemetry-collector --channel 0.130/stable
❯ juju integrate ubuntu-transition-tracker:cos-agent opentelemetry-collector:cos-agent
```

The collector then needs to be related to the COS offers (for example
`send-remote-write` to Mimir and `send-loki-logs` to Loki).

The charm ships a Grafana dashboard (`src/grafana_dashboards/`) and alert rules
(`src/prometheus_alert_rules/`) about the report generation job. At the end of each run,
`ubuntu-transition-tracker.service` writes its result, duration (in total and per step:
`syncmirror`, then `report`) and last success time as
Prometheus metrics, which nginx serves on `localhost:9180/metrics` for the collector to scrape.
If nginx is down, the scrape fails and the generic `HostDown` alert fires.

Host metrics (CPU, memory, disk) come from the node-exporter run by the collector and are
labelled with the collector's application (`opentelemetry-collector`), together with its own
host dashboards and alerts.

The output of each report run goes to the journal and, through rsyslog, to
`/var/log/ubuntu-transition-tracker.log`, which the collector ships to Loki. Like the host
metrics, these logs are labelled with the collector's application.

The charm can also send traces of its own hooks to Tempo, through the collector:

```bash
❯ juju integrate ubuntu-transition-tracker:charm-tracing opentelemetry-collector:receive-traces
```

The collector then needs its `send-traces` endpoint related to Tempo (or to the COS
`otelcol-receive-traces` offer). The traces carry `service.name=ubuntu-transition-tracker`,
without the `-charm` suffix the collector looks for, so they are sampled at the
collector's `tracing_sampling_rate_workload` (1% by default).
When Tempo sends span metrics to Mimir, the dashboard also shows the duration, calls and
errors of the charm event handlers.

## Testing

There are unit tests which can be run directly without influence to
the system and dependencies handled by uv.

```bash
❯ make unit
```

Furthermore there are integration tests. Those could be run directly,
but would the rather invasive juju setup and will via that create and
destroy units. This can be useful to run in an already established
virtual environment along CI.

```bash
❯ make integration
```

If instead integration tests shall be run, but with isolation.
[Spread](https://github.com/canonical/spread/blob/master/README.md)
is configured to create the necessary environment, setup the components needed
and then run the integration tests in there.

```bash
❯ charmcraft.spread -v -debug -reuse
```

For development and debugging it is recommended to select an individual test
from the list of tests, and run it with
[`-reuse` for faster setup](https://github.com/canonical/spread/blob/master/README.md#reuse)
and [`-debug`](https://github.com/canonical/spread/blob/master/README.md#reuse)
to drop into a shell after an error.

```bash
❯ charmcraft.spread -list
lxd:ubuntu-24.04:tests/spread/integration/deploy-charm:juju_3_6
lxd:ubuntu-24.04:tests/spread/integration/ingress:juju_3_6
lxd:ubuntu-24.04:tests/spread/unit/transition-tracker
❯ charmcraft.spread -v -debug -reuse lxd:ubuntu-24.04:tests/spread/integration/deploy-charm:juju_3_6
```

## Contribute to Ubuntu Transition Tracker Operator

Ubuntu Transition Tracker Operator is open source and part of the Canonical family. We would love your help.

If you're interested, start with the [contribution guide](CONTRIBUTING.md).

## License and copyright

Ubuntu Transition Tracker Operator is released under the [GPL-3.0 license](LICENSE).
