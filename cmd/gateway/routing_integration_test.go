package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gomodule/redigo/redis"
)

func routingConfig(t *testing.T, origin string) configuration {
	t.Helper()
	addresses := strings.Split(os.Getenv("ARTIFACTRELAY_ROUTING_ADDRS"), ",")
	if len(addresses) != 3 {
		t.Skip("requires three disposable Redis nodes at ARTIFACTRELAY_ROUTING_ADDRS")
	}
	data, err := os.ReadFile("../../config/gateway.json")
	if err != nil {
		t.Fatal(err)
	}
	c, err := loadConfiguration(bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	c.Origin = origin
	for i := range c.Members {
		c.Members[i].Endpoint = addresses[i]
	}
	return c
}

func routingObserver(t *testing.T, endpoint string) redis.Conn {
	t.Helper()
	c, err := redis.Dial("tcp", endpoint, redis.DialConnectTimeout(time.Second), redis.DialReadTimeout(time.Second), redis.DialWriteTimeout(time.Second))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { c.Close() })
	return c
}

func TestRoutingColdWarmAcrossGateways(t *testing.T) {
	var attempts atomic.Int32
	values := []string{"", "hello", "world"} // Independent oracle: cache-a, cache-b, cache-c.
	digests := make([]string, 3)
	for i, value := range values {
		sum := sha256.Sum256([]byte(value))
		digests[i] = hex.EncodeToString(sum[:])
	}
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		attempts.Add(1)
		for i, digest := range digests {
			if r.URL.Path == "/artifacts/"+digest {
				io.WriteString(w, values[i])
				return
			}
		}
		http.NotFound(w, r)
	}))
	defer origin.Close()
	c := routingConfig(t, origin.URL)
	observers := make([]redis.Conn, 3)
	for i, m := range c.Members {
		observers[i] = routingObserver(t, m.Endpoint)
		for _, digest := range digests {
			cacheCommand(t, observers[i], "DEL", digest)
		}
		cacheCommand(t, observers[i], "CONFIG", "RESETSTAT")
	}
	g, err := newConfiguredGateway(c)
	if err != nil {
		t.Fatal(err)
	}
	defer g.closeCaches()
	first := httptest.NewServer(g)
	defer first.Close()
	slices.Reverse(c.Members)
	other, err := newConfiguredGateway(c)
	if err != nil {
		t.Fatal(err)
	}
	defer other.closeCaches()
	second := httptest.NewServer(other)
	defer second.Close()
	for i, digest := range digests {
		cacheRequest(t, first.URL, digest, []byte(values[i]))
		cacheRequest(t, second.URL, digest, []byte(values[i]))
	}
	if attempts.Load() != 3 {
		t.Fatalf("origin attempts=%d", attempts.Load())
	}
	for i, observer := range observers {
		if calls := evalCalls(t, observer); calls != 2 {
			t.Fatalf("node %d reads=%d want=2", i, calls)
		}
		for j, digest := range digests {
			exists, err := redis.Bool(observer.Do("EXISTS", digest))
			if err != nil || exists != (i == j) {
				t.Fatalf("node %d key %d exists=%v err=%v", i, j, exists, err)
			}
		}
	}
}

func TestRoutingUnavailableOwner(t *testing.T) {
	var attempts atomic.Int32
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { attempts.Add(1); io.WriteString(w, "hello") }))
	defer origin.Close()
	c := routingConfig(t, origin.URL)
	if os.Getenv("ARTIFACTRELAY_OWNER_STOPPED") != "1" {
		c.Members[1].Endpoint = "127.0.0.1:1"
	}
	fingerprint := c.fingerprint()
	g, err := newConfiguredGateway(c)
	if err != nil {
		t.Fatal(err)
	}
	defer g.closeCaches()
	server := httptest.NewServer(g)
	defer server.Close()
	for _, i := range []int{0, 2} {
		observer := routingObserver(t, c.Members[i].Endpoint)
		cacheCommand(t, observer, "DEL", helloDigest)
		cacheCommand(t, observer, "CONFIG", "RESETSTAT")
	}
	for i := 0; i < 2; i++ {
		cacheRequest(t, server.URL, helloDigest, []byte("hello"))
	}
	if attempts.Load() != 2 || c.fingerprint() != fingerprint {
		t.Fatal("failure changed membership or avoided fresh origin retrieval")
	}
	for _, i := range []int{0, 2} {
		observer := routingObserver(t, c.Members[i].Endpoint)
		if evalCalls(t, observer) != 0 {
			t.Fatal("read alternate owner")
		}
		exists, err := redis.Bool(observer.Do("EXISTS", helloDigest))
		if err != nil || exists {
			t.Fatal("wrote alternate owner")
		}
	}
}

func TestRoutingBinaryStartup(t *testing.T) {
	binary := os.Getenv("ARTIFACTRELAY_GATEWAY_BIN")
	if binary == "" {
		t.Skip("requires built gateway at ARTIFACTRELAY_GATEWAY_BIN")
	}
	var attempts atomic.Int32
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { attempts.Add(1); io.WriteString(w, "hello") }))
	defer origin.Close()
	c := routingConfig(t, origin.URL)
	for _, m := range c.Members {
		cacheCommand(t, routingObserver(t, m.Endpoint), "DEL", helloDigest)
	}
	data, err := json.Marshal(c)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(t.TempDir(), "gateway.json")
	if err := os.WriteFile(path, data, 0600); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, binary, path)
	var logs bytes.Buffer
	cmd.Stderr = &logs
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() {
		cancel()
		cmd.Wait()
		if !strings.Contains(logs.String(), "configuration_fingerprint="+c.fingerprint()) {
			t.Errorf("missing fingerprint: %s", logs.String())
		}
	}()
	for {
		conn, err := net.DialTimeout("tcp", "127.0.0.1:8080", 50*time.Millisecond)
		if err == nil {
			conn.Close()
			break
		}
		if ctx.Err() != nil {
			t.Fatal("gateway did not listen before timeout")
		}
		time.Sleep(10 * time.Millisecond)
	}
	cacheRequest(t, "http://127.0.0.1:8080", helloDigest, []byte("hello"))
	cacheRequest(t, "http://127.0.0.1:8080", helloDigest, []byte("hello"))
	if attempts.Load() != 1 {
		t.Fatalf("binary origin attempts=%d", attempts.Load())
	}
	invalid := filepath.Join(t.TempDir(), "invalid.json")
	if err := os.WriteFile(invalid, []byte(`{}`), 0600); err != nil {
		t.Fatal(err)
	}
	rejected := exec.CommandContext(ctx, binary, invalid)
	output, err := rejected.CombinedOutput()
	if err == nil || !bytes.Contains(output, []byte("schema_version")) {
		t.Fatalf("startup did not validate before binding: %v %s", err, output)
	}
}
