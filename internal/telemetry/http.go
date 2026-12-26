// Package telemetry records bounded HTTP diagnostics for the gateway and origin.
package telemetry

import (
	"context"
	"io"
	"log"
	"log/slog"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync/atomic"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/collectors"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

var Logger = slog.New(slog.NewJSONHandler(os.Stderr, nil))

// net/http's default error log can include an untrusted request or panic value.
var ServerErrors = log.New(io.Discard, "", 0)

type HTTP struct {
	Registry  *prometheus.Registry
	metrics   http.Handler
	Active    *prometheus.GaugeVec
	Bytes     *prometheus.CounterVec
	requests  *prometheus.CounterVec
	durations *prometheus.HistogramVec
	outcomes  *prometheus.CounterVec
	sequence  atomic.Uint64
	service   string
}

func New(service string) *HTTP {
	registry := prometheus.NewRegistry()
	h := &HTTP{
		Registry: registry, service: service,
		Active:    prometheus.NewGaugeVec(prometheus.GaugeOpts{Name: "artifactrelay_active", Help: "Current work by stage."}, []string{"work"}),
		Bytes:     prometheus.NewCounterVec(prometheus.CounterOpts{Name: "artifactrelay_bytes_total", Help: "Artifact bytes by direction."}, []string{"direction"}),
		requests:  prometheus.NewCounterVec(prometheus.CounterOpts{Name: "artifactrelay_requests_total", Help: "Completed HTTP requests by canonical route and status."}, []string{"route", "status"}),
		durations: prometheus.NewHistogramVec(prometheus.HistogramOpts{Name: "artifactrelay_request_duration_seconds", Help: "HTTP handler duration.", Buckets: prometheus.DefBuckets}, []string{"route"}),
		outcomes:  prometheus.NewCounterVec(prometheus.CounterOpts{Name: "artifactrelay_outcomes_total", Help: "HTTP completion outcomes."}, []string{"route", "outcome"}),
	}
	registry.MustRegister(collectors.NewGoCollector(), collectors.NewProcessCollector(collectors.ProcessCollectorOpts{}), h.requests, h.durations, h.outcomes, h.Active, h.Bytes)
	h.metrics = promhttp.HandlerFor(registry, promhttp.HandlerOpts{MaxRequestsInFlight: 1, DisableCompression: true})
	for _, route := range []string{"artifact", "health", "other"} {
		h.durations.WithLabelValues(route)
		for _, status := range []string{"0", "200", "400", "404", "405", "413", "500", "502", "503", "504"} {
			h.requests.WithLabelValues(route, status)
		}
		for _, outcome := range []string{"ok", "aborted", "canceled", "internal_error", "request_body_not_allowed", "invalid_request_target", "gateway_draining", "route_not_found", "method_not_allowed", "invalid_digest", "unsupported_request_feature", "overloaded", "retrieval_timeout", "artifact_not_found", "origin_failure", "origin_invalid_artifact", "not_found", "origin_unavailable"} {
			h.outcomes.WithLabelValues(route, outcome)
		}
	}
	h.Bytes.WithLabelValues("delivered")
	h.Active.WithLabelValues("request")
	return h
}

func (h *HTTP) Scrape(w http.ResponseWriter, r *http.Request) bool {
	if r.Method != http.MethodGet || r.RequestURI != "/metrics" || r.ContentLength > 0 || len(r.TransferEncoding) > 0 {
		return false
	}
	h.metrics.ServeHTTP(w, r)
	return true
}

type Response struct {
	http.ResponseWriter
	http    *HTTP
	start   time.Time
	route   string
	id      uint64
	Shared  uint64
	Status  int
	Outcome string
}

func (h *HTTP) Start(w http.ResponseWriter, r *http.Request) *Response {
	route := "other"
	switch {
	case strings.HasPrefix(r.URL.Path, "/artifacts/"):
		route = "artifact"
	case r.URL.Path == "/livez" || r.URL.Path == "/readyz":
		route = "health"
	}
	return &Response{ResponseWriter: w, http: h, start: time.Now(), route: route, id: h.sequence.Add(1), Outcome: "ok"}
}

func (w *Response) Unwrap() http.ResponseWriter { return w.ResponseWriter }

func (w *Response) WriteHeader(status int) {
	w.Status = status
	w.ResponseWriter.WriteHeader(status)
}

func (w *Response) Write(body []byte) (int, error) {
	if w.Status == 0 {
		w.Status = http.StatusOK
	}
	n, err := w.ResponseWriter.Write(body)
	if w.Status == http.StatusOK && w.route == "artifact" {
		w.http.Bytes.WithLabelValues("delivered").Add(float64(n))
	}
	if err != nil {
		w.Outcome = "aborted"
	}
	return n, err
}

func (w *Response) Finish(ctx context.Context) {
	if w.Status == 0 {
		w.Outcome = "aborted"
	}
	if ctx.Err() == context.Canceled {
		w.Outcome = "canceled"
	}
	elapsed := time.Since(w.start)
	h := w.http
	h.requests.WithLabelValues(w.route, strconv.Itoa(w.Status)).Inc()
	h.durations.WithLabelValues(w.route).Observe(elapsed.Seconds())
	h.outcomes.WithLabelValues(w.route, w.Outcome).Inc()
	Logger.Info("request", "service", h.service, "request_id", w.id, "shared_id", w.Shared, "route", w.route, "status", w.Status, "outcome", w.Outcome, "duration_us", elapsed.Microseconds())
}
