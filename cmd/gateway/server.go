package main

import (
	"context"
	"errors"
	"net"
	"net/http"
	"sync"
	"time"
)

var errOverloaded = errors.New("origin socket capacity exhausted")

type boundedConn struct {
	net.Conn
	once    sync.Once
	release func()
}

func (c *boundedConn) Close() error {
	err := c.Conn.Close()
	c.once.Do(c.release)
	return err
}

type boundedListener struct {
	net.Listener
	slots chan struct{}
}

func (l *boundedListener) Accept() (net.Conn, error) {
	for {
		conn, err := l.Listener.Accept()
		if err != nil {
			return nil, err
		}
		select {
		case l.slots <- struct{}{}:
			return &boundedConn{Conn: conn, release: func() { <-l.slots }}, nil
		default:
			conn.Close()
		}
	}
}

func originDialer() func(context.Context, string, string) (net.Conn, error) {
	slots := make(chan struct{}, 4)
	dialer := &net.Dialer{Timeout: 2 * time.Second, FallbackDelay: -1}
	return func(ctx context.Context, network, address string) (net.Conn, error) {
		select {
		case slots <- struct{}{}:
		default:
			return nil, errOverloaded
		}
		conn, err := dialer.DialContext(ctx, network, address)
		if err != nil {
			<-slots
			return nil, err
		}
		// Transport may finish dialing after caller cancellation; retain the socket permit until Close.
		return &boundedConn{Conn: conn, release: func() { <-slots }}, nil
	}
}

func newServer(handler http.Handler) *http.Server {
	return &http.Server{
		Handler:           handler,
		ReadHeaderTimeout: time.Second,
		WriteTimeout:      5 * time.Second,
		IdleTimeout:       5 * time.Second,
		MaxHeaderBytes:    8192,
	}
}

type responseState struct {
	http.ResponseWriter
	committed bool
}

func (w *responseState) Unwrap() http.ResponseWriter { return w.ResponseWriter }

func (w *responseState) WriteHeader(status int) {
	w.committed = true
	w.ResponseWriter.WriteHeader(status)
}

func (w *responseState) Write(body []byte) (int, error) {
	w.committed = true
	return w.ResponseWriter.Write(body)
}
