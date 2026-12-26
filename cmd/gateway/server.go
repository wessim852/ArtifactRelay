package main

import (
	"artifactrelay/internal/httpserver"
	"artifactrelay/internal/telemetry"
	"context"
	"errors"
	"net"
	"net/http"
	"time"
)

var errOverloaded = errors.New("origin socket capacity exhausted")

func originDialer(metrics *gatewayMetrics) func(context.Context, string, string) (net.Conn, error) {
	slots := make(chan struct{}, 4)
	dialer := &net.Dialer{Timeout: 2 * time.Second, FallbackDelay: -1}
	return func(ctx context.Context, network, address string) (net.Conn, error) {
		select {
		case slots <- struct{}{}:
		default:
			metrics.rejections.WithLabelValues("origin_socket").Inc()
			return nil, errOverloaded
		}
		conn, err := dialer.DialContext(ctx, network, address)
		if err != nil {
			<-slots
			return nil, err
		}
		// Transport may finish dialing after caller cancellation; retain the socket permit until Close.
		return &httpserver.Conn{Conn: conn, Release: func() { <-slots }}, nil
	}
}

func newServer(handler http.Handler) *http.Server {
	return &http.Server{
		Handler:           handler,
		ErrorLog:          telemetry.ServerErrors,
		ReadHeaderTimeout: time.Second,
		WriteTimeout:      5 * time.Second,
		IdleTimeout:       5 * time.Second,
		MaxHeaderBytes:    8192,
	}
}
