# 11: Observe retrieval without making monitoring a dependency

**What to build:** An operator can explain retrieval, failures and resource use using bounded metrics, logs and one dashboard, while clients continue retrieving if monitoring stops.

**Blocked by:** 08 — Retrieve through two gateways behind NGINX.

Status: ready-for-agent

- [ ] Export the approved gateway/origin request, latency, error, cache-outcome, origin-attempt/active-work, coalescing/rejection, integrity and process signals using an explicit Prometheus registry and bounded labels.
- [ ] Exclude artifact identifiers, arbitrary raw paths, payloads, secrets and unbounded upstream/error text from labels/logs. Verify the full registry fits 2,000 samples per target, including base collectors.
- [ ] Scrape every five seconds with a one-second timeout. Keep internal metrics/Prometheus private and publish only the approved Grafana UI on loopback alongside the API proxy.
- [ ] Provision one useful dashboard with the pinned Prometheus/Grafana versions. Verify actual queries under 256 MiB/0.5 CPU Prometheus and 256 MiB/0.25 CPU Grafana; preserve the earlier Grafana OOM/startup evidence and stop if the mandatory profile fails under load.
- [ ] Retain metrics for six hours or 128 MiB of blocks while accounting for head/WAL within the one-GiB directory allowance. Verify effective writable paths and retention behavior.
- [ ] Configure two five-MiB rotated log files per container and one-MiB nonblocking logging buffers; demonstrate bounded rotation/drop behavior and explain that logs are not an audit trail or sole correctness oracle.
- [ ] Stop/saturate monitoring and prove retrieval remains independent. Use private direct assertions for transient maxima and Redis/container snapshots without adding exporters, tracing, alert delivery or log search.
- [ ] Export required evidence before telemetry/log expiry and record monitoring/logging state for later acceptance and measurements.
