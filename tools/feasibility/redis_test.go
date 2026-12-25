package feasibility

import (
	"context"
	"errors"
	"os"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/gomodule/redigo/redis"
)

const boundedRead = `#!lua flags=no-writes
local size = redis.call('STRLEN', KEYS[1])
if size > 1048576 then return {'oversized'} end
local value = redis.call('GET', KEYS[1])
if value == false then return {'miss'} end
return {'hit', value}
`

func redisAddress(t *testing.T) string {
	t.Helper()
	address := os.Getenv("ARTIFACTRELAY_REDIS_ADDR")
	if address == "" {
		t.Skip("Redis feasibility probe requires ARTIFACTRELAY_REDIS_ADDR")
	}
	return address
}

func redisDial(ctx context.Context, address string) (redis.Conn, error) {
	return redis.DialContext(ctx, "tcp", address,
		redis.DialReadTimeout(100*time.Millisecond),
		redis.DialWriteTimeout(100*time.Millisecond))
}

func redisConn(t *testing.T) redis.Conn {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	conn, err := redisDial(ctx, redisAddress(t))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = conn.Close() })
	return conn
}

func seedRedisValue(t *testing.T, conn redis.Conn, key string, size int) {
	t.Helper()
	if _, err := conn.Do("DEL", key); err != nil {
		t.Fatal(err)
	}
	if size < 0 {
		return
	}
	if size <= 1<<20 {
		if _, err := conn.Do("SET", key, strings.Repeat("x", size)); err != nil {
			t.Fatal(err)
		}
		return
	}
	// Fault setup only: restore the approved limit before the read under test.
	if _, err := conn.Do("CONFIG", "SET", "proto-max-bulk-len", size); err != nil {
		t.Fatal(err)
	}
	defer func() {
		if _, err := conn.Do("CONFIG", "SET", "proto-max-bulk-len", 1<<20); err != nil {
			t.Fatal(err)
		}
	}()
	chunk := strings.Repeat("x", 1<<20)
	for remaining := size; remaining > 0; {
		n := min(remaining, len(chunk))
		if _, err := conn.Do("APPEND", key, chunk[:n]); err != nil {
			t.Fatal(err)
		}
		remaining -= n
	}
}

func TestRedisEffectiveLimits(t *testing.T) {
	conn := redisConn(t)
	want := map[string]string{
		"maxmemory":                 "67108864",
		"maxmemory-policy":          "allkeys-lru",
		"maxclients":                "64",
		"maxmemory-clients":         "33554432",
		"client-query-buffer-limit": "4194304",
		"proto-max-bulk-len":        "1048576",
		"appendonly":                "no",
		"save":                      "",
	}
	for key, expected := range want {
		got, err := redis.StringMap(conn.Do("CONFIG", "GET", key))
		if err != nil {
			t.Fatal(err)
		}
		if got[key] != expected {
			t.Fatalf("%s=%q, want %q", key, got[key], expected)
		}
	}
	got, err := redis.StringMap(conn.Do("CONFIG", "GET", "client-output-buffer-limit"))
	if err != nil || !strings.Contains(got["client-output-buffer-limit"], "normal 4194304 0 0") {
		t.Fatalf("normal output limit mismatch: %v, %v", got, err)
	}
}

func TestRedisBoundedReadAndEmptyValues(t *testing.T) {
	conn := redisConn(t)
	key := "artifactrelay:day1:bounded-read"
	t.Cleanup(func() { _, _ = conn.Do("DEL", key) })
	for _, tc := range []struct {
		name string
		size int
		tag  string
	}{
		{"missing", -1, "miss"},
		{"empty", 0, "hit"},
		{"exact-limit", 1 << 20, "hit"},
		{"oversized", (1 << 20) + 1, "oversized"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			seedRedisValue(t, conn, key, tc.size)
			ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
			defer cancel()
			values, err := redis.Values(redis.DoContext(conn, ctx, "EVAL", boundedRead, 1, key))
			if err != nil {
				t.Fatal(err)
			}
			if len(values) == 0 {
				t.Fatal("empty script result")
			}
			tag, err := redis.String(values[0], nil)
			if err != nil || tag != tc.tag {
				t.Fatalf("tag=%q error=%v, want %q", tag, err, tc.tag)
			}
			if tag == "hit" {
				if len(values) != 2 {
					t.Fatalf("hit result has %d fields", len(values))
				}
				body, err := redis.Bytes(values[1], nil)
				if err != nil || len(body) != tc.size {
					t.Fatalf("payload bytes=%d error=%v, want %d", len(body), err, tc.size)
				}
			} else if len(values) != 1 {
				t.Fatal("missing/oversized result unexpectedly returned data")
			}
		})
	}
	if _, err := conn.Do("DEL", key); err != nil {
		t.Fatal(err)
	}
	if _, err := conn.Do("LPUSH", key, "wrong-type"); err != nil {
		t.Fatal(err)
	}
	_, err := conn.Do("EVAL", boundedRead, 1, key)
	if err == nil || !strings.Contains(err.Error(), "WRONGTYPE") {
		t.Fatalf("wrong-type entry did not yield a typed failure: %v", err)
	}
}

func TestRedisOversizedReadAllocation(t *testing.T) {
	conn := redisConn(t)
	key := "artifactrelay:day1:large-entry"
	t.Cleanup(func() { _, _ = conn.Do("DEL", key) })
	seedRedisValue(t, conn, key, 8<<20)
	var before, after runtime.MemStats
	runtime.ReadMemStats(&before)
	values, err := redis.Values(conn.Do("EVAL", boundedRead, 1, key))
	runtime.ReadMemStats(&after)
	if err != nil {
		t.Fatal(err)
	}
	if len(values) == 0 {
		t.Fatal("empty script result")
	}
	tag, err := redis.String(values[0], nil)
	if err != nil || tag != "oversized" || len(values) != 1 {
		t.Fatalf("unexpected large-value result: %v, %v", values, err)
	}
	allocated := after.TotalAlloc - before.TotalAlloc
	if allocated >= 1<<20 {
		t.Fatalf("rejecting 8 MiB entry allocated %d client bytes", allocated)
	}
	t.Logf("stored_bytes=%d client_allocated_bytes=%d", 8<<20, allocated)
}

func TestRedisPoolDoesNotWaitAtCapacity(t *testing.T) {
	address := redisAddress(t)
	pool := &redis.Pool{
		MaxActive: 8,
		MaxIdle:   8,
		Wait:      false,
		DialContext: func(ctx context.Context) (redis.Conn, error) {
			return redisDial(ctx, address)
		},
	}
	t.Cleanup(func() { _ = pool.Close() })
	for i := 0; i < 8; i++ {
		conn, err := pool.GetContext(context.Background())
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _ = conn.Close() })
	}
	start := time.Now()
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	conn, err := pool.GetContext(ctx)
	if conn != nil {
		_ = conn.Close()
	}
	if !errors.Is(err, redis.ErrPoolExhausted) {
		t.Fatalf("exhausted pool error=%v", err)
	}
	if elapsed := time.Since(start); elapsed > 250*time.Millisecond {
		t.Fatalf("pool rejection waited %s", elapsed)
	}
	if pool.ActiveCount() != 8 {
		t.Fatalf("pool has %d connections", pool.ActiveCount())
	}
}

func TestRedisCancellationClosesLocalConnection(t *testing.T) {
	for _, parentBudget := range []time.Duration{time.Second, 80 * time.Millisecond} {
		t.Run(parentBudget.String(), func(t *testing.T) {
			parent, cancelParent := context.WithTimeout(context.Background(), parentBudget)
			defer cancelParent()
			ctx, cancel := context.WithTimeout(parent, 100*time.Millisecond)
			defer cancel()
			start := time.Now()
			conn, err := redisDial(ctx, redisAddress(t))
			if err != nil {
				t.Fatal(err)
			}
			defer conn.Close()
			_, err = redis.DoContext(conn, ctx, "BLPOP", "artifactrelay:day1:never-written", 0)
			elapsed := time.Since(start)
			budget := min(parentBudget, 100*time.Millisecond)
			if err == nil || elapsed < budget-50*time.Millisecond || elapsed > budget+50*time.Millisecond {
				t.Fatalf("cancellation error=%v elapsed=%s budget=%s epsilon=50ms", err, elapsed, budget)
			}
			if conn.Err() == nil {
				t.Fatal("canceled connection remained usable")
			}
			t.Logf("dial+I/O local_cancel_elapsed=%s budget=%s error=%v", elapsed, budget, err)
		})
	}
}

func TestRedisConcurrentPoolBoundsActualSockets(t *testing.T) {
	address := redisAddress(t)
	const name = "artifactrelay-day1-concurrent"
	pool := &redis.Pool{
		MaxActive: 8, MaxIdle: 8, Wait: false,
		DialContext: func(ctx context.Context) (redis.Conn, error) {
			return redis.DialContext(ctx, "tcp", address,
				redis.DialClientName(name), redis.DialReadTimeout(100*time.Millisecond),
				redis.DialWriteTimeout(100*time.Millisecond))
		},
	}
	defer pool.Close()
	type result struct {
		conn    redis.Conn
		err     error
		elapsed time.Duration
	}
	start := make(chan struct{})
	results := make(chan result, 32)
	for i := 0; i < 32; i++ {
		go func() {
			<-start
			ctx, cancel := context.WithTimeout(context.Background(), time.Second)
			defer cancel()
			t0 := time.Now()
			conn, err := pool.GetContext(ctx)
			results <- result{conn, err, time.Since(t0)}
		}()
	}
	close(start)
	successes, rejected := 0, 0
	for i := 0; i < 32; i++ {
		r := <-results
		if r.conn != nil {
			defer r.conn.Close()
		}
		if r.err == nil {
			successes++
		} else if errors.Is(r.err, redis.ErrPoolExhausted) && r.elapsed <= 250*time.Millisecond {
			rejected++
		} else {
			t.Errorf("unexpected acquisition: error=%v elapsed=%s", r.err, r.elapsed)
		}
	}
	// A separate diagnostic socket observes the eight held pool sockets.
	clients, err := redis.String(redisConn(t).Do("CLIENT", "LIST"))
	if err != nil {
		t.Fatal(err)
	}
	actual := strings.Count(clients, "name="+name+" ")
	if successes != 8 || rejected != 24 || actual != 8 {
		t.Fatalf("successes=%d rejected=%d actual_named_sockets=%d", successes, rejected, actual)
	}
	t.Logf("32 simultaneous acquisitions: held=%d rejected=%d redis_observed_sockets=%d", successes, rejected, actual)
}
