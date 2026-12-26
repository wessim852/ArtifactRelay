package main

import (
	"artifactrelay/internal/httpserver"
	"artifactrelay/internal/telemetry"
	"context"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"
)

func run(args []string) error {
	if len(args) != 1 {
		return fmt.Errorf("usage: gateway config.json")
	}
	file, err := os.Open(args[0])
	if err != nil {
		return err
	}
	c, err := loadConfiguration(file)
	file.Close()
	if err != nil {
		return err
	}
	g, err := newConfiguredGateway(c)
	if err != nil {
		return err
	}
	defer g.closeCaches()
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM)
	defer signal.Stop(stop)
	telemetry.Logger.Info("configuration_fingerprint="+c.fingerprint(), "membership_version", c.MembershipVersion)
	listener, err := net.Listen("tcp", ":8080")
	if err != nil {
		return err
	}
	server := newServer(g)
	served := make(chan error, 1)
	go func() {
		served <- server.Serve(httpserver.Bounded(listener, 64, g.metrics.rejections.WithLabelValues("inbound_socket").Inc))
	}()
	select {
	case err := <-served:
		return err
	case <-stop:
		return g.drain(server, time.Now().Add(5*time.Second))
	}
}

func (g *gateway) drain(server *http.Server, deadline time.Time) error {
	g.shared.mu.Lock()
	g.shared.draining = true
	g.shared.mu.Unlock()

	ctx, cancel := context.WithDeadline(context.Background(), deadline)
	defer cancel()
	done := make(chan struct{})
	var shutdownErr error
	go func() {
		shutdownErr = server.Shutdown(ctx)
		g.shared.work.Wait()
		close(done)
	}()
	select {
	case <-done:
		if shutdownErr == nil && time.Now().Before(deadline) {
			if g.shared.incomplete {
				return fmt.Errorf("drain=incomplete")
			}
			telemetry.Logger.Info("drain=clean")
			return nil
		}
	case <-ctx.Done():
	}

	closed := make(chan struct{})
	go func() {
		server.Close()
		g.shared.mu.Lock()
		for _, retrieval := range g.shared.active {
			retrieval.cancel()
		}
		g.shared.mu.Unlock()
		g.client.CloseIdleConnections()
		<-done
		close(closed)
	}()
	select {
	case <-closed:
		return fmt.Errorf("drain=forced")
	case <-time.After(time.Until(deadline.Add(time.Second))):
		return fmt.Errorf("drain=forced cleanup=incomplete")
	}
}

func newConfiguredGateway(c configuration) (*gateway, error) {
	if err := c.validate(); err != nil {
		return nil, err
	}
	r, err := newRing(c.Members)
	if err != nil {
		return nil, err
	}
	g, err := newGateway(c.Origin)
	if err != nil {
		return nil, err
	}
	g.ring, g.caches = r, make(map[string]*redisCache, len(c.Members))
	for _, m := range c.Members {
		cache, err := newRedisCache(m.Endpoint)
		if err != nil {
			g.closeCaches()
			return nil, err
		}
		g.caches[m.ID] = cache
		g.metrics.registerNode(m.ID)
	}
	return g, nil
}

func (g *gateway) closeCaches() {
	for _, cache := range g.caches {
		cache.pool.Close()
	}
}

func main() {
	if err := run(os.Args[1:]); err != nil {
		switch err.Error() {
		case errInvalidVersion.Error(), "drain=incomplete", "drain=forced", "drain=forced cleanup=incomplete":
			telemetry.Logger.Error(err.Error())
		default:
			telemetry.Logger.Error("gateway stopped")
		}
		os.Exit(1)
	}
}
