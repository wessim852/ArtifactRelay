package main

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gomodule/redigo/redis"
)

func TestGatewayCacheCapacityIncludesSimultaneousDials(t *testing.T) {
	address, observer := cachePeer(t)
	cacheCommand(t, observer, "DEL", helloDigest)
	t.Cleanup(func() { cacheCommand(t, observer, "DEL", helloDigest) })
	var attempts, dials atomic.Int32
	g, base := cachedGateway(t, address, http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		attempts.Add(1)
		io.WriteString(w, "hello")
	}))
	cache := g.caches["cache"]
	dial := cache.pool.DialContext
	started := make(chan struct{}, 8)
	release := make(chan struct{})
	// Synthetic acquisition barrier; released dials still connect to real Redis.
	cache.pool.DialContext = func(ctx context.Context) (redis.Conn, error) {
		dials.Add(1)
		started <- struct{}{}
		select {
		case <-release:
		case <-ctx.Done():
			return nil, ctx.Err()
		}
		return dial(ctx)
	}
	var clients sync.WaitGroup
	defer func() {
		close(release)
		clients.Wait()
	}()
	for i := range 8 {
		clients.Go(func() {
			response, err := http.Get(base + "/artifacts/" + fmt.Sprintf("%064x", i))
			if err != nil {
				t.Error(err)
				return
			}
			defer response.Body.Close()
			io.Copy(io.Discard, response.Body)
		})
	}
	for range 8 {
		select {
		case <-started:
		case <-time.After(time.Second):
			t.Fatal("eight simultaneous dial reservations were not observed")
		}
	}
	start := time.Now()
	cacheRequest(t, base, helloDigest, []byte("hello"))
	elapsed := time.Since(start)
	if elapsed > 250*time.Millisecond || dials.Load() != 8 || attempts.Load() != 1 {
		t.Fatalf("dial capacity waited/escaped: elapsed=%s dials=%d origin=%d", elapsed, dials.Load(), attempts.Load())
	}
	t.Logf("eight dial reservations held; ninth read/refill acquired no socket, fallback=%s", elapsed)
}
