package main

import (
	"artifactrelay/internal/telemetry"
	"github.com/prometheus/client_golang/prometheus"
)

type gatewayMetrics struct {
	*telemetry.HTTP
	attempts, joins                                          prometheus.Counter
	originDuration                                           prometheus.Histogram
	originResults, integrity, rejections, cache, sharedStops *prometheus.CounterVec
}

func newGatewayMetrics() *gatewayMetrics {
	m := &gatewayMetrics{
		HTTP:           telemetry.New("gateway"),
		attempts:       prometheus.NewCounter(prometheus.CounterOpts{Name: "artifactrelay_origin_attempts_total", Help: "Origin HTTP attempts started."}),
		joins:          prometheus.NewCounter(prometheus.CounterOpts{Name: "artifactrelay_coalesced_total", Help: "Clients joining existing shared retrievals."}),
		originDuration: prometheus.NewHistogram(prometheus.HistogramOpts{Name: "artifactrelay_origin_duration_seconds", Help: "Origin fetch duration including verification.", Buckets: prometheus.DefBuckets}),
		originResults:  prometheus.NewCounterVec(prometheus.CounterOpts{Name: "artifactrelay_origin_results_total", Help: "Completed origin attempts."}, []string{"outcome"}),
		integrity:      prometheus.NewCounterVec(prometheus.CounterOpts{Name: "artifactrelay_integrity_failures_total", Help: "Rejected invalid artifact candidates."}, []string{"source"}),
		rejections:     prometheus.NewCounterVec(prometheus.CounterOpts{Name: "artifactrelay_rejections_total", Help: "Capacity rejections."}, []string{"stage"}),
		cache:          prometheus.NewCounterVec(prometheus.CounterOpts{Name: "artifactrelay_cache_total", Help: "Cache operation results by configured node."}, []string{"node", "operation", "result"}),
	}
	m.sharedStops = prometheus.NewCounterVec(prometheus.CounterOpts{Name: "artifactrelay_shared_stops_total", Help: "Shared work interrupted by deadline or shutdown."}, []string{"reason"})
	m.sharedStops.WithLabelValues("deadline")
	m.sharedStops.WithLabelValues("shutdown")
	m.Registry.MustRegister(m.attempts, m.joins, m.originDuration, m.originResults, m.integrity, m.rejections, m.cache, m.sharedStops)
	m.Bytes.WithLabelValues("fetched")
	m.rejections.WithLabelValues("cache")
	m.rejections.WithLabelValues("origin_socket")
	m.rejections.WithLabelValues("inbound_socket")
	for _, stage := range []string{"request", "shared", "origin"} {
		m.Active.WithLabelValues(stage)
		m.rejections.WithLabelValues(stage)
	}
	for _, result := range []string{"ok", "internal_error", "artifact_not_found", "origin_failure", "origin_invalid_artifact", "retrieval_timeout", "overloaded", "canceled"} {
		m.originResults.WithLabelValues(result)
	}
	for _, source := range []string{"cache", "origin"} {
		m.integrity.WithLabelValues(source)
	}
	return m
}

func (m *gatewayMetrics) registerNode(node string) {
	for _, result := range []string{"hit", "miss", "error", "corrupt", "oversized", "pool_exhausted"} {
		m.cache.WithLabelValues(node, "read", result)
	}
	for _, result := range []string{"stored", "error", "skipped", "pool_exhausted"} {
		m.cache.WithLabelValues(node, "write", result)
	}
}

func (m *gatewayMetrics) cacheResult(id uint64, node, operation, result, reason string) {
	m.cache.WithLabelValues(node, operation, result).Inc()
	if result == "corrupt" || result == "oversized" {
		m.integrity.WithLabelValues("cache").Inc()
	}
	if result == "pool_exhausted" {
		m.rejections.WithLabelValues("cache").Inc()
	}
	logger := telemetry.Logger
	if reason != "" {
		logger = logger.With("reason", reason)
	}
	logger.Info("cache", "shared_id", id, "node", node, "operation", operation, "outcome", result)
}
