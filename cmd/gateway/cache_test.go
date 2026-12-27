package main

import (
	"artifactrelay/internal/telemetry"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"io"
	"log/slog"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gomodule/redigo/redis"
)

func TestGatewayCacheReadErrorDiagnostics(t *testing.T) {
	for _, tc := range []struct{ reason, reply string }{
		{"timeout", ""}, {"connection", "close"}, {"redis", "-ERR private text\r\n"},
		{"invalid_reply", "*1\r\n+bad\r\n"}, {"invalid_reply", "?bad\r\n"},
	} {
		t.Run(tc.reason, func(t *testing.T) {
			var logs bytes.Buffer
			logger := telemetry.Logger
			telemetry.Logger = slog.New(slog.NewJSONHandler(&logs, nil))
			t.Cleanup(func() { telemetry.Logger = logger })
			ln, err := net.Listen("tcp", "127.0.0.1:0")
			if err != nil {
				t.Fatal(err)
			}
			defer ln.Close()
			go func() {
				conn, err := ln.Accept()
				if err != nil {
					return
				}
				defer conn.Close()
				if tc.reply == "" {
					io.Copy(io.Discard, conn)
					return
				}
				buf := make([]byte, 4096)
				conn.Read(buf)
				if tc.reply != "close" {
					io.WriteString(conn, tc.reply)
				}
			}()
			g, _ := cachedGateway(t, ln.Addr().String(), http.NotFoundHandler())
			for i := 0; i < cap(g.fetches); i++ {
				g.fetches <- struct{}{}
			}
			w := httptest.NewRecorder()
			g.ServeHTTP(w, httptest.NewRequest("GET", "/artifacts/"+helloDigest, nil))
			if w.Code != 503 || !strings.Contains(w.Body.String(), "overloaded") {
				t.Fatal("expected origin admission rejection")
			}
			out := logs.String()
			if !strings.Contains(out, `"outcome":"error"`) || !strings.Contains(out, `"reason":"`+tc.reason+`"`) ||
				strings.Contains(out, "private text") || strings.Contains(out, ln.Addr().String()) {
				t.Fatalf("missing or unsafe diagnostic for %s", tc.reason)
			}
		})
	}
}

func cachePeer(t *testing.T) (string, redis.Conn) {
	t.Helper()
	address := os.Getenv("ARTIFACTRELAY_REDIS_ADDR")
	if address == "" {
		t.Skip("requires disposable Redis at ARTIFACTRELAY_REDIS_ADDR")
	}
	conn, err := redis.Dial("tcp", address, redis.DialConnectTimeout(time.Second), redis.DialReadTimeout(time.Second), redis.DialWriteTimeout(time.Second))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { conn.Close() })
	return address, conn
}

func cacheCommand(t *testing.T, conn redis.Conn, name string, args ...interface{}) interface{} {
	t.Helper()
	reply, err := conn.Do(name, args...)
	if err != nil {
		t.Fatalf("setup/observation %s failed: %v", name, err)
	}
	return reply
}

func evalCalls(t *testing.T, observer redis.Conn) int {
	t.Helper()
	info, err := redis.String(observer.Do("INFO", "commandstats"))
	if err != nil {
		t.Fatal(err)
	}
	for _, line := range strings.Split(info, "\r\n") {
		if strings.HasPrefix(line, "cmdstat_eval:calls=") {
			n, err := strconv.Atoi(strings.Split(strings.TrimPrefix(line, "cmdstat_eval:calls="), ",")[0])
			if err != nil {
				t.Fatal(err)
			}
			return n
		}
	}
	return 0
}

func seedOversized(t *testing.T, observer redis.Conn, digest string) {
	t.Helper()
	cacheCommand(t, observer, "CONFIG", "SET", "proto-max-bulk-len", 8<<20)
	defer func() {
		cacheCommand(t, observer, "CONFIG", "SET", "proto-max-bulk-len", artifactLimit)
	}()
	chunk := bytes.Repeat([]byte("x"), artifactLimit)
	for i := 0; i < 8; i++ {
		cacheCommand(t, observer, "APPEND", digest, chunk)
	}
}

func TestGatewayCacheInvalidCandidatesAndEmpty(t *testing.T) {
	address, observer := cachePeer(t)
	for _, scenario := range []string{"missing", "corrupt", "oversized", "wrong-type", "missing-empty", "valid-empty", "exact-limit"} {
		t.Run(scenario, func(t *testing.T) {
			body := []byte("hello")
			if strings.Contains(scenario, "empty") {
				body = nil
			} else if scenario == "exact-limit" {
				body = bytes.Repeat([]byte("a"), artifactLimit)
			}
			sum := sha256.Sum256(body)
			digest := hex.EncodeToString(sum[:])
			cacheCommand(t, observer, "DEL", digest)
			t.Cleanup(func() { cacheCommand(t, observer, "DEL", digest) })
			switch scenario {
			case "corrupt":
				cacheCommand(t, observer, "SET", digest, "jello")
			case "oversized":
				seedOversized(t, observer, digest)
			case "wrong-type":
				cacheCommand(t, observer, "LPUSH", digest, "hello")
			case "valid-empty", "exact-limit":
				cacheCommand(t, observer, "SET", digest, body)
			}
			var attempts atomic.Int32
			_, base := cachedGateway(t, address, http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				attempts.Add(1)
				w.Write(body)
			}))
			before := evalCalls(t, observer)
			var memBefore, memAfter runtime.MemStats
			runtime.ReadMemStats(&memBefore)
			cacheRequest(t, base, digest, body)
			runtime.ReadMemStats(&memAfter)
			wantAttempts := int32(1)
			if scenario == "valid-empty" || scenario == "exact-limit" {
				wantAttempts = 0
			}
			if attempts.Load() != wantAttempts || evalCalls(t, observer)-before != 1 {
				t.Fatalf("origin=%d want=%d; owner reads=%d want=1", attempts.Load(), wantAttempts, evalCalls(t, observer)-before)
			}
			if scenario == "oversized" {
				allocated := memAfter.TotalAlloc - memBefore.TotalAlloc
				if allocated >= 2<<20 {
					t.Fatalf("8 MiB cache rejection allocated %d bytes including HTTP/origin", allocated)
				}
				t.Logf("stored=8MiB gateway+HTTP+origin allocated=%d bytes", allocated)
				limits, err := redis.StringMap(observer.Do("CONFIG", "GET", "proto-max-bulk-len"))
				if err != nil || limits["proto-max-bulk-len"] != "1048576" {
					t.Fatalf("seeding allowance not restored: %v %v", limits, err)
				}
			}
			stored, err := redis.Bytes(observer.Do("GET", digest))
			if err != nil || !bytes.Equal(stored, body) {
				t.Fatalf("invalid refill: bytes=%d err=%v", len(stored), err)
			}
		})
	}
}

func TestGatewayCacheWriteFailurePreservesSuccess(t *testing.T) {
	address, observer := cachePeer(t)
	cacheCommand(t, observer, "DEL", helloDigest)
	// An ACL-denied SET is a real Redis write failure without delaying reads.
	cacheCommand(t, observer, "ACL", "SETUSER", "default", "-set")
	t.Cleanup(func() { cacheCommand(t, observer, "ACL", "SETUSER", "default", "+set") })
	var attempts atomic.Int32
	_, base := cachedGateway(t, address, http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		attempts.Add(1)
		io.WriteString(w, "hello")
	}))
	before := evalCalls(t, observer)
	cacheRequest(t, base, helloDigest, []byte("hello"))
	if attempts.Load() != 1 || evalCalls(t, observer)-before != 1 {
		t.Fatal("failed write caused a retry")
	}
	if exists, err := redis.Bool(observer.Do("EXISTS", helloDigest)); err != nil || exists {
		t.Fatalf("write unexpectedly succeeded: %v %v", exists, err)
	}
}

func TestGatewayCacheDisconnectedAndUnavailable(t *testing.T) {
	address, observer := cachePeer(t)
	cacheCommand(t, observer, "SET", helloDigest, "hello")
	t.Cleanup(func() { cacheCommand(t, observer, "DEL", helloDigest) })
	var attempts atomic.Int32
	_, base := cachedGateway(t, address, http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		attempts.Add(1)
		io.WriteString(w, "hello")
	}))
	cacheRequest(t, base, helloDigest, []byte("hello"))
	cacheCommand(t, observer, "CLIENT", "KILL", "TYPE", "normal", "SKIPME", "yes")
	before := evalCalls(t, observer)
	cacheRequest(t, base, helloDigest, []byte("hello"))
	if attempts.Load() != 1 || evalCalls(t, observer) != before {
		t.Fatal("disconnected idle connection must fall back without retrying the read")
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	unavailable := listener.Addr().String()
	listener.Close()
	_, base = cachedGateway(t, unavailable, http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		attempts.Add(1)
		io.WriteString(w, "hello")
	}))
	cacheRequest(t, base, helloDigest, []byte("hello"))
	if attempts.Load() != 2 {
		t.Fatalf("unavailable cache origin attempts=%d, want two total", attempts.Load())
	}
}

func TestGatewayCacheDoesNotStoreInvalidOrigin(t *testing.T) {
	address, observer := cachePeer(t)
	for _, status := range []int{200, 404, 500} {
		t.Run(strconv.Itoa(status), func(t *testing.T) {
			cacheCommand(t, observer, "DEL", helloDigest)
			var attempts atomic.Int32
			_, base := cachedGateway(t, address, http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				attempts.Add(1)
				w.WriteHeader(status)
				io.WriteString(w, "jello")
			}))
			response, err := http.Get(base + "/artifacts/" + helloDigest)
			if err != nil {
				t.Fatal(err)
			}
			defer response.Body.Close()
			body, err := io.ReadAll(response.Body)
			want := 502
			if status == 404 {
				want = 404
			}
			if err != nil || response.StatusCode != want || bytes.Contains(body, []byte("jello")) || attempts.Load() != 1 {
				t.Fatalf("status=%d body=%q origin=%d error=%v", response.StatusCode, body, attempts.Load(), err)
			}
			if exists, err := redis.Bool(observer.Do("EXISTS", helloDigest)); err != nil || exists {
				t.Fatalf("invalid origin was cached: %v %v", exists, err)
			}
		})
	}
}

// The proxy forwards commands to real Redis but gates replies to hold eight reads.
func heldRedisReplies(t *testing.T, address string) (string, <-chan struct{}, *atomic.Int32, func()) {
	t.Helper()
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	var accepts atomic.Int32
	eight := make(chan struct{})
	release := make(chan struct{})
	var once sync.Once
	var workers sync.WaitGroup
	workers.Go(func() {
		for {
			downstream, err := listener.Accept()
			if err != nil {
				return
			}
			workers.Go(func() {
				defer downstream.Close()
				upstream, err := net.DialTimeout("tcp", address, time.Second)
				if err != nil {
					t.Error(err)
					return
				}
				defer upstream.Close()
				if accepts.Add(1) == 8 {
					close(eight)
				}
				upstream.SetDeadline(time.Now().Add(time.Second))
				workers.Go(func() { io.Copy(upstream, downstream) })
				<-release
				io.Copy(downstream, upstream)
			})
		}
	})
	unblock := func() { once.Do(func() { close(release) }) }
	t.Cleanup(func() { listener.Close(); unblock(); workers.Wait() })
	return listener.Addr().String(), eight, &accepts, unblock
}

func TestGatewayCacheCapacityIncludesIdleSockets(t *testing.T) {
	address, observer := cachePeer(t)
	cacheCommand(t, observer, "SET", helloDigest, "hello")
	t.Cleanup(func() { cacheCommand(t, observer, "DEL", helloDigest) })
	var digests []string
	for i := range 8 {
		body := "cache capacity " + strconv.Itoa(i)
		sum := sha256.Sum256([]byte(body))
		digest := hex.EncodeToString(sum[:])
		digests = append(digests, digest)
		cacheCommand(t, observer, "SET", digest, body)
		t.Cleanup(func() { cacheCommand(t, observer, "DEL", digest) })
	}
	proxy, eight, accepts, unblock := heldRedisReplies(t, address)
	var attempts atomic.Int32
	g, base := cachedGateway(t, proxy, http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		attempts.Add(1)
		io.WriteString(w, "hello")
	}))
	var requests sync.WaitGroup
	for _, digest := range digests {
		requests.Go(func() {
			response, err := http.Get(base + "/artifacts/" + digest)
			if err != nil {
				t.Error(err)
				return
			}
			defer response.Body.Close()
			io.Copy(io.Discard, response.Body)
			if response.StatusCode != 200 && response.StatusCode != 503 {
				t.Errorf("held request status=%d", response.StatusCode)
			}
		})
	}
	defer requests.Wait()
	select {
	case <-eight:
	case <-time.After(time.Second):
		t.Fatal("eight Redis connections were not acquired")
	}
	start := time.Now()
	cacheRequest(t, base, helloDigest, []byte("hello"))
	if elapsed := time.Since(start); elapsed > 50*time.Millisecond {
		t.Fatalf("pool exhaustion waited instead of falling back: %s", elapsed)
	}
	if accepts.Load() != 8 || attempts.Load() != 1 {
		t.Fatalf("while reads held: dials=%d origin=%d", accepts.Load(), attempts.Load())
	}
	unblock()
	requests.Wait()
	// All eight now-idle sockets still count against the same cap.
	cacheRequest(t, base, helloDigest, []byte("hello"))
	if accepts.Load() != 8 || attempts.Load() != 1 {
		t.Fatalf("idle sockets escaped cap: dials=%d origin=%d", accepts.Load(), attempts.Load())
	}
	waitForRequests(t, g, 0)
	stats := g.caches["cache"].pool.Stats()
	if stats.ActiveCount != 8 || stats.IdleCount != 8 {
		t.Fatalf("pool did not settle to eight bounded idle sockets: %+v", stats)
	}
}

func TestGatewayCacheStallBudget(t *testing.T) {
	for _, acquisitionDelay := range []time.Duration{0, 60 * time.Millisecond} {
		t.Run(acquisitionDelay.String(), func(t *testing.T) {
			listener, err := net.Listen("tcp", "127.0.0.1:0")
			if err != nil {
				t.Fatal(err)
			}
			var connections sync.WaitGroup
			var accepts atomic.Int32
			defer func() { listener.Close(); connections.Wait() }()
			connections.Go(func() {
				for {
					conn, err := listener.Accept()
					if err != nil {
						return
					}
					accepts.Add(1)
					connections.Go(func() {
						defer conn.Close()
						io.Copy(io.Discard, conn)
					})
				}
			})
			var attempts atomic.Int32
			originStarted := make(chan time.Time, 1)
			g, base := cachedGateway(t, listener.Addr().String(), http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				attempts.Add(1)
				originStarted <- time.Now()
				io.WriteString(w, "hello")
			}))
			if acquisitionDelay != 0 {
				cache := g.caches["cache"]
				dial := cache.pool.DialContext
				// Synthetic scheduling delay includes acquisition in the native Redis I/O budget.
				cache.pool.DialContext = func(ctx context.Context) (redis.Conn, error) {
					timer := time.NewTimer(acquisitionDelay)
					defer timer.Stop()
					select {
					case <-timer.C:
					case <-ctx.Done():
						return nil, ctx.Err()
					}
					return dial(ctx)
				}
			}
			start := time.Now()
			cacheRequest(t, base, helloDigest, []byte("hello"))
			elapsed := time.Since(start)
			readElapsed := (<-originStarted).Sub(start)
			if readElapsed < 50*time.Millisecond || readElapsed > 150*time.Millisecond {
				t.Fatalf("isolated cache read budget elapsed=%s want=100ms +/-50ms", readElapsed)
			}
			// Independent 100 ms read and refill budgets, plus the specified observation epsilon.
			if elapsed < 180*time.Millisecond || elapsed > 300*time.Millisecond || attempts.Load() != 1 || accepts.Load() != 2 {
				t.Fatalf("stall elapsed=%s origin=%d sockets=%d", elapsed, attempts.Load(), accepts.Load())
			}
			t.Logf("isolated read=%s; stalled read + failed refill elapsed=%s; local sockets closed", readElapsed, elapsed)
			listener.Close()
		})
	}
}
func TestGatewayCacheAbandonmentKeepsIndependentBudget(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	commandSeen := make(chan struct{})
	peerClosed := make(chan error, 1)
	go func() {
		conn, err := listener.Accept()
		if err != nil {
			peerClosed <- err
			return
		}
		defer conn.Close()
		conn.SetDeadline(time.Now().Add(time.Second))
		buffer := make([]byte, 4096)
		if _, err := conn.Read(buffer); err != nil {
			peerClosed <- err
			return
		}
		close(commandSeen)
		_, err = io.Copy(io.Discard, conn)
		peerClosed <- err
	}()
	var attempts atomic.Int32
	_, base := cachedGateway(t, listener.Addr().String(), http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		attempts.Add(1)
	}))
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	request, err := http.NewRequestWithContext(ctx, "GET", base+"/artifacts/"+helloDigest, nil)
	if err != nil {
		t.Fatal(err)
	}
	requestDone := make(chan error, 1)
	go func() {
		response, err := http.DefaultClient.Do(request)
		if response != nil {
			response.Body.Close()
		}
		requestDone <- err
	}()
	select {
	case <-commandSeen:
	case <-time.After(time.Second):
		t.Fatal("cache command was not observed")
	}
	cancel()
	if err := <-requestDone; err == nil {
		t.Fatal("client did not cancel")
	}
	select {
	case err := <-peerClosed:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(150 * time.Millisecond):
		t.Fatal("independent cache deadline did not close local Redis I/O")
	}
	deadline := time.Now().Add(time.Second)
	for attempts.Load() == 0 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	if attempts.Load() != 1 {
		t.Fatalf("abandoned retrieval must still perform its bounded fallback: origin attempts=%d", attempts.Load())
	}
}

func TestCacheConfigurationRejectsInvalidAddresses(t *testing.T) {
	for _, address := range []string{"", "redis", "redis:", ":6379", "redis:0", "redis:65536", "redis://redis:6379"} {
		if cache, err := newRedisCache(address); err == nil {
			cache.pool.Close()
			t.Errorf("accepted invalid cache address %q", address)
		}
	}
}

func cachedGateway(t *testing.T, address string, handler http.Handler) (*gateway, string) {
	t.Helper()
	origin := httptest.NewServer(handler)
	t.Cleanup(origin.Close)
	g, err := newGateway(origin.URL)
	if err != nil {
		t.Fatal(err)
	}
	cache, err := newRedisCache(address)
	if err != nil {
		t.Fatal(err)
	}
	g.ring, err = newRing([]member{{ID: "cache", Endpoint: address}})
	if err != nil {
		t.Fatal(err)
	}
	g.caches = map[string]*redisCache{"cache": cache}
	t.Cleanup(g.closeCaches)
	server := httptest.NewServer(g)
	t.Cleanup(server.Close)
	return g, server.URL
}

func cacheRequest(t *testing.T, base, digest string, expected []byte) {
	t.Helper()
	client := &http.Client{Timeout: time.Second}
	response, err := client.Get(base + "/artifacts/" + digest)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	body, err := io.ReadAll(response.Body)
	if err != nil || response.StatusCode != 200 || !bytes.Equal(body, expected) {
		t.Fatalf("status=%d body length=%d err=%v", response.StatusCode, len(body), err)
	}
	if response.ContentLength != int64(len(expected)) || response.Header.Get("Content-Type") != "application/octet-stream" || response.Header.Get("Cache-Control") != "no-store" {
		t.Fatalf("incorrect success headers: %v", response.Header)
	}
}

func TestGatewayCacheColdThenVerifiedHit(t *testing.T) {
	address, observer := cachePeer(t)
	if _, err := observer.Do("DEL", helloDigest); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { observer.Do("DEL", helloDigest) })
	var attempts atomic.Int32
	_, base := cachedGateway(t, address, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		attempts.Add(1)
		io.WriteString(w, "hello")
	}))
	cacheRequest(t, base, helloDigest, []byte("hello"))
	stored, err := redis.Bytes(observer.Do("GET", helloDigest))
	if err != nil || !bytes.Equal(stored, []byte("hello")) {
		t.Fatalf("refill=%q err=%v", stored, err)
	}
	cacheRequest(t, base, helloDigest, []byte("hello"))
	if attempts.Load() != 1 {
		t.Fatalf("origin attempts=%d, want one cold attempt and no warm attempt", attempts.Load())
	}
	response, err := http.Get(base + "/metrics")
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	data, err := io.ReadAll(response.Body)
	if err != nil {
		t.Fatal(err)
	}
	for _, result := range []string{`operation="read",result="hit"`, `operation="read",result="miss"`, `operation="write",result="stored"`} {
		if !strings.Contains(string(data), `artifactrelay_cache_total{node="cache",`+result+"} 1\n") {
			t.Errorf("missing %s", result)
		}
	}
	if ttl, err := redis.Int(observer.Do("TTL", helloDigest)); err != nil || ttl != -1 {
		t.Fatalf("cache entry must have no TTL: %d %v", ttl, err)
	}
}
