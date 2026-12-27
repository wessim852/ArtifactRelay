package main

import (
	"bufio"
	"context"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestGatewaySharedOverlapAndCancellation(t *testing.T) {
	for _, scenario := range []string{"all-complete", "initiator", "waiter", "all", "panic"} {
		t.Run(scenario, func(t *testing.T) {
			started := make(chan struct{}, 64)
			aborted := make(chan struct{}, 64)
			release := make(chan struct{}, 1)
			var attempts atomic.Int32
			origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				attempts.Add(1)
				started <- struct{}{}
				select {
				case <-release:
					io.WriteString(w, "hello")
				case <-r.Context().Done():
					aborted <- struct{}{}
				}
			}))
			defer origin.Close()
			defer close(release)
			g, err := newGateway(origin.URL)
			if err != nil {
				t.Fatal(err)
			}
			transport := g.client.Transport
			if scenario == "panic" {
				g.client.Transport = panicAfterOriginTransport{transport}
			}
			server := httptest.NewServer(g)
			defer server.Close()
			var clients []net.Conn
			request := "GET /artifacts/" + helloDigest + " HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n"
			connect := func() net.Conn {
				conn, err := net.Dial("tcp", server.Listener.Addr().String())
				if err != nil {
					t.Fatal(err)
				}
				t.Cleanup(func() { conn.Close() })
				conn.SetDeadline(time.Now().Add(4 * time.Second))
				if _, err := io.WriteString(conn, request); err != nil {
					t.Fatal(err)
				}
				return conn
			}
			for i := range 32 {
				clients = append(clients, connect())
				if i == 0 {
					select {
					case <-started:
					case <-time.After(time.Second):
						t.Fatal("cold origin did not start")
					}
				}
			}
			waitForRequests(t, g, 32)
			// A reserved request slot can precede the join. Hold publication until
			// the gateway reports all 31 joins, independently of the origin count.
			deadline := time.Now().Add(time.Second)
			for {
				w := httptest.NewRecorder()
				g.ServeHTTP(w, httptest.NewRequest("GET", "/metrics", nil))
				if strings.Contains(w.Body.String(), "artifactrelay_coalesced_total 31\n") {
					break
				}
				if time.Now().After(deadline) {
					t.Fatal("missing joins before origin release")
				}
				time.Sleep(time.Millisecond)
			}
			t.Log("32 admitted, 31 joins before publication")
			checkHealth(t, server.Listener.Addr().String())
			start := time.Now()
			response, body := rawRequest(t, server.Listener.Addr().String(), request, "GET")
			if response.StatusCode != 503 || string(body) != "{\"error\":\"overloaded\"}\n" || time.Since(start) > 250*time.Millisecond {
				t.Fatalf("request capacity: status=%d body=%q elapsed=%s", response.StatusCode, body, time.Since(start))
			}
			remaining := clients[:0:0]
			for i, conn := range clients {
				if scenario == "all" || (scenario == "initiator" && i == 0) || (scenario == "waiter" && i == 15) {
					conn.Close()
				} else {
					remaining = append(remaining, conn)
				}
			}
			waitForRequests(t, g, len(remaining))
			select {
			case <-aborted:
				t.Fatal("caller cancellation aborted the origin")
			default:
			}
			if len(remaining) == 0 {
				remaining = append(remaining, connect())
				waitForRequests(t, g, 1)
			}
			release <- struct{}{}
			for _, conn := range remaining {
				response, err := http.ReadResponse(bufio.NewReader(conn), nil)
				if err != nil {
					t.Fatal(err)
				}
				body, err := io.ReadAll(response.Body)
				response.Body.Close()
				status, expected := 200, "hello"
				if scenario == "panic" {
					status, expected = 500, "{\"error\":\"internal_error\"}\n"
				}
				if err != nil || response.StatusCode != status || string(body) != expected {
					t.Fatalf("status=%d body=%q err=%v", response.StatusCode, body, err)
				}
			}
			waitForRequests(t, g, 0)
			if attempts.Load() != 1 || len(g.fetches) != 0 {
				t.Fatalf("origin attempts=%d active fetches=%d", attempts.Load(), len(g.fetches))
			}
			if scenario == "panic" {
				g.client.Transport = transport
				release <- struct{}{}
				cacheRequest(t, server.URL, helloDigest, []byte("hello"))
				if attempts.Load() != 2 {
					t.Fatalf("panic recovery retained completed work: attempts=%d", attempts.Load())
				}
			}
			t.Logf("32 admitted overlapping requests; cancellation=%s; origin attempts=1", scenario)
		})
	}
}

func (s *sharedRetrievals) start(digest string, load func(context.Context, string) ([]byte, *retrievalError)) (*sharedRetrieval, *retrievalError) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.startLocked(digest, func(ctx context.Context, key string, _ uint64) ([]byte, *retrievalError) { return load(ctx, key) })
}

func TestSharedRetrievalAbandonedCapacityAndCleanup(t *testing.T) {
	var shared sharedRetrievals
	started := make(chan string, 34)
	release := make(map[string]chan struct{})
	for i := range 34 {
		release[fmt.Sprint(i)] = make(chan struct{})
	}
	defer func() {
		for _, barrier := range release {
			select {
			case <-barrier:
			default:
				close(barrier)
			}
		}
	}()
	load := func(ctx context.Context, digest string) ([]byte, *retrievalError) {
		started <- digest
		select {
		case <-release[digest]:
			return []byte("hello"), nil
		case <-ctx.Done():
			return nil, &retrievalError{504, "retrieval_timeout"}
		}
	}
	var calls []*sharedRetrieval
	for i := range 32 {
		call, failure := shared.start(fmt.Sprint(i), load)
		if failure != nil {
			t.Fatal(failure)
		}
		calls = append(calls, call)
	}
	for range 32 {
		select {
		case <-started:
		case <-time.After(time.Second):
			t.Fatal("32 independent retrievals did not start")
		}
	}
	canceled, cancel := context.WithCancel(context.Background())
	cancel()
	for _, call := range calls {
		if body, failure := call.wait(canceled); len(body) != 0 || failure == nil || failure.status != 504 {
			t.Fatalf("canceled caller: body=%q failure=%v", body, failure)
		}
	}
	start := time.Now()
	if _, failure := shared.start("32", load); failure == nil || failure.status != 503 || time.Since(start) > 250*time.Millisecond {
		t.Fatalf("abandoned capacity: failure=%v elapsed=%s", failure, time.Since(start))
	}
	joined, failure := shared.start("0", load)
	if failure != nil {
		t.Fatal("joining existing work at capacity:", failure)
	}
	select {
	case digest := <-started:
		t.Fatalf("rejected/joined request started new work: %s", digest)
	default:
	}
	close(release["0"])
	if body, failure := joined.wait(context.Background()); failure != nil || string(body) != "hello" {
		t.Fatalf("joined result: body=%q failure=%v", body, failure)
	}
	replacement, failure := shared.start("32", load)
	if failure != nil {
		t.Fatal("completed work did not release capacity:", failure)
	}
	close(release["32"])
	if _, failure := replacement.wait(context.Background()); failure != nil {
		t.Fatal(failure)
	}
	for i, call := range calls {
		if i != 0 {
			close(release[fmt.Sprint(i)])
		}
		if _, failure := call.wait(context.Background()); failure != nil {
			t.Fatal(failure)
		}
	}
	// Same-digest work must run again after completion, including failures.
	for _, outcome := range []*retrievalError{nil, {404, "artifact_not_found"}, {502, "origin_failure"}, nil} {
		var ran atomic.Bool
		call, failure := shared.start("0", func(context.Context, string) ([]byte, *retrievalError) {
			ran.Store(true)
			return []byte("fresh"), outcome
		})
		if failure != nil {
			t.Fatal(failure)
		}
		body, failure := call.wait(context.Background())
		if !ran.Load() || failure != outcome || string(body) != "fresh" {
			t.Fatalf("completed entry retained: ran=%v body=%q failure=%v", ran.Load(), body, failure)
		}
	}
}

func TestSharedRetrievalDeadlineAndCompletionRaces(t *testing.T) {
	var shared sharedRetrievals
	start := time.Now()
	var calls []*sharedRetrieval
	canceled, cancel := context.WithCancel(context.Background())
	cancel()
	for i := range 32 {
		call, failure := shared.start(fmt.Sprint(i), func(ctx context.Context, _ string) ([]byte, *retrievalError) {
			<-ctx.Done()
			// A candidate arriving at the deadline must not turn timeout into success.
			return []byte("hello"), nil
		})
		if failure != nil {
			t.Fatal(failure)
		}
		calls = append(calls, call)
		if _, failure := call.wait(canceled); failure == nil || failure.status != 504 {
			t.Fatal("abandoned caller did not return:", failure)
		}
	}
	for _, call := range calls {
		body, failure := call.wait(context.Background())
		if len(body) != 0 || failure == nil || failure.status != 504 {
			t.Fatalf("deadline: body=%q failure=%v", body, failure)
		}
	}
	elapsed := time.Since(start)
	if elapsed < 2750*time.Millisecond || elapsed > 3250*time.Millisecond {
		t.Fatalf("deadline elapsed=%s", elapsed)
	}
	t.Logf("32 abandoned shared retrievals: deadline=%s; late successes discarded", elapsed)
	for range 100 {
		call, failure := shared.start("0", func(context.Context, string) ([]byte, *retrievalError) { return []byte("hello"), nil })
		if failure != nil {
			t.Fatal(failure)
		}
		if _, failure := call.wait(context.Background()); failure != nil {
			t.Fatal("deadline retained entry or permit:", failure)
		}
		ctx, cancel := context.WithCancel(context.Background())
		cancel()
		if body, failure := call.wait(ctx); len(body) != 0 || failure == nil || failure.status != 504 {
			t.Fatalf("both completion and cancellation ready: body=%q failure=%v", body, failure)
		}
	}
}

type panicAfterOriginTransport struct{ base http.RoundTripper }

func (t panicAfterOriginTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	response, err := t.base.RoundTrip(r)
	if err != nil {
		return response, err
	}
	response.Body.Close()
	panic("private details")
}

func TestGatewaySharedRetrievalSurvivesInitiatorCancellation(t *testing.T) {
	started := make(chan struct{}, 2)
	release := make(chan struct{})
	var attempts atomic.Int32
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		attempts.Add(1)
		started <- struct{}{}
		select {
		case <-release:
			io.WriteString(w, "hello")
		case <-r.Context().Done():
		}
	}))
	defer origin.Close()
	defer close(release)
	g, err := newGateway(origin.URL)
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(g)
	defer server.Close()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	req, _ := http.NewRequestWithContext(ctx, "GET", server.URL+"/artifacts/"+helloDigest, nil)
	done := make(chan error, 1)
	go func() {
		response, err := http.DefaultClient.Do(req)
		if response != nil {
			response.Body.Close()
		}
		done <- err
	}()
	select {
	case <-started:
	case <-time.After(time.Second):
		t.Fatal("origin did not start")
	}
	cancel()
	if err := <-done; err == nil {
		t.Fatal("initiator did not cancel")
	}
	waitForRequests(t, g, 0)

	result := make(chan *httptest.ResponseRecorder, 1)
	go func() {
		w := httptest.NewRecorder()
		g.ServeHTTP(w, httptest.NewRequest("GET", "/artifacts/"+helloDigest, nil))
		result <- w
	}()
	waitForRequests(t, g, 1)
	// The first fetch stays held while the replacement caller is admitted.
	release <- struct{}{}
	select {
	case w := <-result:
		if w.Code != 200 || w.Body.String() != "hello" || attempts.Load() != 1 {
			t.Fatalf("status=%d body=%q attempts=%d", w.Code, w.Body.String(), attempts.Load())
		}
	case <-time.After(2500 * time.Millisecond):
		t.Fatal("remaining caller did not receive the shared result")
	}
}

func waitForRequests(t *testing.T, g *gateway, want int) {
	t.Helper()
	deadline := time.Now().Add(time.Second)
	for len(g.requests) != want {
		if time.Now().After(deadline) {
			t.Fatalf("admitted requests=%d, want %d", len(g.requests), want)
		}
		time.Sleep(time.Millisecond)
	}
}
