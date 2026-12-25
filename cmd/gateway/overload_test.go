package main

import (
	"bufio"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"runtime"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestGatewayOverloadIncomingTimeouts(t *testing.T) {
	g, err := newGateway("http://127.0.0.1:1")
	if err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	_, address := startProductionGateway(t, g, listener)
	for _, tc := range []struct {
		name, wire string
		budget     time.Duration
	}{
		{"headers", "GET /artifacts/", time.Second},
		{"idle", "GET /unknown HTTP/1.1\r\nHost: gateway\r\n\r\n", 5 * time.Second},
	} {
		t.Run(tc.name, func(t *testing.T) {
			conn, err := net.Dial("tcp", address)
			if err != nil {
				t.Fatal(err)
			}
			defer conn.Close()
			start := time.Now()
			if _, err := io.WriteString(conn, tc.wire); err != nil {
				t.Fatal(err)
			}
			reader := bufio.NewReader(conn)
			if tc.name == "idle" {
				response, err := http.ReadResponse(reader, nil)
				if err != nil {
					t.Fatal(err)
				}
				io.Copy(io.Discard, response.Body)
				response.Body.Close()
				start = time.Now()
			}
			epsilon := min(250*time.Millisecond, max(50*time.Millisecond, tc.budget/10))
			conn.SetReadDeadline(start.Add(tc.budget + epsilon))
			_, err = io.ReadAll(reader)
			elapsed := time.Since(start)
			if err != nil || elapsed < tc.budget-epsilon || elapsed > tc.budget+epsilon {
				t.Fatalf("closure elapsed=%s budget=%s epsilon=%s err=%v", elapsed, tc.budget, epsilon, err)
			}
			t.Logf("native closure elapsed=%s budget=%s epsilon=%s", elapsed, tc.budget, epsilon)
		})
	}
}

func TestGatewayOverloadStalledBodyAndPipelining(t *testing.T) {
	var attempts atomic.Int32
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		attempts.Add(1)
		io.WriteString(w, "hello")
	}))
	defer origin.Close()
	g, err := newGateway(origin.URL)
	if err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	_, address := startProductionGateway(t, g, listener)
	start := time.Now()
	response, body := rawRequest(t, address, "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nContent-Length: 1\r\n\r\n", "GET")
	if response.StatusCode != 413 || string(body) != "{\"error\":\"request_body_not_allowed\"}\n" || attempts.Load() != 0 || time.Since(start) > 250*time.Millisecond {
		t.Fatalf("stalled body: status=%d body=%q attempts=%d elapsed=%s", response.StatusCode, body, attempts.Load(), time.Since(start))
	}
	for _, size := range []int{8192, 12288, 16384} {
		conn, err := net.Dial("tcp", address)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { conn.Close() })
		conn.SetDeadline(time.Now().Add(2 * time.Second))
		prefix := "GET /unknown HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\nX-Pad: "
		wire := "GET /unknown HTTP/1.1\r\nHost: gateway\r\n\r\n" + prefix + strings.Repeat("x", size-len(prefix)-4) + "\r\n\r\n"
		if _, err := io.WriteString(conn, wire); err != nil {
			t.Fatal(err)
		}
		reader := bufio.NewReader(conn)
		for i := range 2 {
			response, err := http.ReadResponse(reader, nil)
			if err != nil {
				t.Fatal(err)
			}
			io.Copy(io.Discard, response.Body)
			response.Body.Close()
			want := 404
			if i == 1 && size == 16384 {
				want = 431
			}
			if response.StatusCode != want {
				t.Fatalf("pipeline position=%d head=%d status=%d want=%d", i, size, response.StatusCode, want)
			}
		}
		t.Logf("pipelined head_bytes=%d accepted=%v", size, size < 16384)
	}
}

func TestGatewayOverloadSlowDeliveryCleanup(t *testing.T) {
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		io.WriteString(w, strings.Repeat("x", 1<<20))
	}))
	defer origin.Close()
	g, err := newGateway(origin.URL)
	if err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	server := newServer(g)
	closed := make(chan time.Time, 1)
	server.ConnState = func(_ net.Conn, state http.ConnState) {
		if state == http.StateClosed {
			closed <- time.Now()
		}
	}
	done := make(chan error, 1)
	go func() { done <- server.Serve(smallWriteListener{listener}) }()
	defer func() { server.Close(); <-done }()
	conn, err := net.Dial("tcp", listener.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(6 * time.Second))
	start := time.Now()
	io.WriteString(conn, "GET /artifacts/8f990ba0b577b51cf009ea049368c16bbda1b21e1b93be07a824758bb253c39b HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n")
	response, err := http.ReadResponse(bufio.NewReader(conn), nil)
	if err != nil || response.StatusCode != 200 {
		t.Fatalf("delivery headers: response=%v err=%v", response, err)
	}
	select {
	case end := <-closed:
		elapsed := end.Sub(start)
		if elapsed < 4750*time.Millisecond || elapsed > 5250*time.Millisecond {
			t.Fatalf("request delivery deadline elapsed=%s want=5s +/-250ms", elapsed)
		}
		t.Logf("blocked delivery closed after %s", elapsed)
	case <-time.After(time.Until(start.Add(5250 * time.Millisecond))):
		t.Fatal("blocked delivery exceeded request observation budget")
	}
	body, err := io.ReadAll(response.Body)
	response.Body.Close()
	if err == nil || len(body) >= artifactLimit || len(g.requests) != 0 || len(g.fetches) != 0 {
		t.Fatalf("delivery cleanup: bytes=%d err=%v requests=%d fetches=%d", len(body), err, len(g.requests), len(g.fetches))
	}
}

func TestGatewayOverloadFailureCleanupTrends(t *testing.T) {
	var attempts, active atomic.Int32
	var status atomic.Int32
	status.Store(500)
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		attempts.Add(1)
		active.Add(1)
		defer active.Add(-1)
		w.WriteHeader(int(status.Load()))
	}))
	defer origin.Close()
	g, err := newGateway(origin.URL)
	if err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	_, address := startProductionGateway(t, g, listener)
	client := &http.Client{Transport: &http.Transport{DisableKeepAlives: true}, Timeout: 10 * time.Second}
	defer client.CloseIdleConnections()
	request := func(digest string) int {
		response, err := client.Get("http://" + address + "/artifacts/" + digest)
		if err != nil {
			t.Error(err)
			return 0
		}
		defer response.Body.Close()
		body, err := io.ReadAll(response.Body)
		if err != nil || len(body) > 100 || response.Header.Get("Cache-Control") != "no-store" {
			t.Errorf("failure response: body=%q err=%v", body, err)
		}
		return response.StatusCode
	}
	settle := func() {
		t.Helper()
		deadline := time.Now().Add(6 * time.Second)
		for {
			g.shared.mu.Lock()
			shared := len(g.shared.active)
			g.shared.mu.Unlock()
			if len(g.requests) == 0 && len(g.fetches) == 0 && shared == 0 && active.Load() == 0 {
				return
			}
			if time.Now().After(deadline) {
				t.Fatalf("cleanup: requests=%d fetches=%d shared=%d origin=%d", len(g.requests), len(g.fetches), shared, active.Load())
			}
			time.Sleep(time.Millisecond)
		}
	}
	// Warm the HTTP machinery before comparing retained resources, not allocation churn.
	request(helloDigest)
	settle()
	runtime.GC()
	var baseline runtime.MemStats
	runtime.ReadMemStats(&baseline)
	baselineGoroutines := runtime.NumGoroutine()
	baselineFDs, err := os.ReadDir("/proc/self/fd")
	if err != nil {
		t.Fatal(err)
	}
	for round, failure := range []int{500, 404, 0} {
		if failure == 0 {
			origin.Close()
		} else {
			status.Store(int32(failure))
		}
		// Sequential same-digest failures must make fresh independent attempts.
		before := attempts.Load()
		for range 16 {
			want := 502
			if failure == 404 {
				want = 404
			}
			if got := request(helloDigest); got != want {
				t.Fatalf("failure=%d status=%d want=%d", failure, got, want)
			}
		}
		if failure != 0 && attempts.Load()-before != 16 {
			t.Fatalf("fresh failures: attempts=%d want=16", attempts.Load()-before)
		}
		before = attempts.Load()
		var clients sync.WaitGroup
		for i := range 128 {
			if i%32 == 0 {
				clients.Wait()
			}
			clients.Go(func() {
				got := request(fmt.Sprintf("%064x", round*128+i))
				if got != 503 && got != 502 && !(failure == 404 && got == 404) {
					t.Errorf("burst status=%d failure=%d", got, failure)
				}
			})
		}
		clients.Wait()
		settle()
		if attempts.Load()-before > 128 {
			t.Fatal("burst caused retries")
		}
		runtime.GC()
		var memory runtime.MemStats
		runtime.ReadMemStats(&memory)
		fds, err := os.ReadDir("/proc/self/fd")
		if err != nil {
			t.Fatal(err)
		}
		goroutines := runtime.NumGoroutine()
		t.Logf("round=%d failure=%d origin_attempts=%d retained_heap=%d baseline_heap=%d goroutines=%d baseline_goroutines=%d fds=%d baseline_fds=%d; local work empty", round, failure, attempts.Load()-before, memory.HeapAlloc, baseline.HeapAlloc, goroutines, baselineGoroutines, len(fds), len(baselineFDs))
		if memory.HeapAlloc > baseline.HeapAlloc+8<<20 || goroutines > baselineGoroutines+8 || len(fds) > len(baselineFDs)+8 {
			t.Fatal("unexplained retained resource growth after failure burst")
		}
	}
}
