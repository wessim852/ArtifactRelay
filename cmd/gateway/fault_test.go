package main

import (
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

func TestGatewayOriginExactResponseHeadBoundary(t *testing.T) {
	for _, size := range []int{8191, 8192, 8193} {
		t.Run(fmt.Sprint(size), func(t *testing.T) {
			prefix := "HTTP/1.1 200 OK\r\nContent-Length: 5\r\nX-Pad: "
			head := prefix + strings.Repeat("x", size-len(prefix)-4) + "\r\n\r\n"
			origin := rawOrigin(t, func(c net.Conn) { io.WriteString(c, head+"hello") })
			g, err := newGateway(origin)
			if err != nil {
				t.Fatal(err)
			}
			server := httptest.NewServer(g)
			defer server.Close()
			response, body := rawRequest(t, server.Listener.Addr().String(), "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n", "GET")
			status, want := 200, "hello"
			if size > 8192 {
				status, want = 502, "{\"error\":\"origin_failure\"}\n"
			}
			if response.StatusCode != status || string(body) != want {
				t.Fatalf("head=%d status=%d body=%q; want %d %q", len(head), response.StatusCode, body, status, want)
			}
			t.Logf("response_head_bytes=%d status_line=%d headers_and_delimiters=%d status=%d", len(head), len("HTTP/1.1 200 OK\r\n"), len(head)-len("HTTP/1.1 200 OK\r\n"), response.StatusCode)
		})
	}
}

func TestGatewayRefusedOriginFreshDials(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	address := listener.Addr().String()
	listener.Close()
	g, err := newGateway("http://" + address)
	if err != nil {
		t.Fatal(err)
	}
	var attempts atomic.Int32
	transport := g.client.Transport.(*http.Transport)
	dial := transport.DialContext
	transport.DialContext = func(ctx context.Context, network, address string) (net.Conn, error) {
		attempts.Add(1)
		return dial(ctx, network, address)
	}
	server := httptest.NewServer(g)
	defer server.Close()
	for i := range 3 {
		response, body := rawRequest(t, server.Listener.Addr().String(), "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n", "GET")
		if response.StatusCode != 502 || string(body) != "{\"error\":\"origin_failure\"}\n" || attempts.Load() != int32(i+1) {
			t.Fatalf("status=%d body=%q dials=%d want=%d", response.StatusCode, body, attempts.Load(), i+1)
		}
	}
}

func TestGatewayOriginBudgetAcrossPhases(t *testing.T) {
	for _, tc := range []struct {
		name   string
		parent time.Duration
		reply  func(net.Conn)
	}{
		{"delayed_headers", 5 * time.Second, func(c net.Conn) { io.Copy(io.Discard, c) }},
		{"slow_body", 5 * time.Second, func(c net.Conn) {
			io.WriteString(c, "HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n")
			for _, b := range "hello" {
				time.Sleep(500 * time.Millisecond)
				if _, err := c.Write([]byte{byte(b)}); err != nil {
					return
				}
			}
		}},
		{"cumulative_headers_and_body", 5 * time.Second, func(c net.Conn) {
			time.Sleep(900 * time.Millisecond)
			io.WriteString(c, "HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhell")
			time.Sleep(1300 * time.Millisecond)
			io.WriteString(c, "o")
		}},
		{"remaining_parent", 250 * time.Millisecond, func(c net.Conn) { io.Copy(io.Discard, c) }},
	} {
		t.Run(tc.name, func(t *testing.T) {
			g, err := newGateway(rawOrigin(t, tc.reply))
			if err != nil {
				t.Fatal(err)
			}
			ctx, cancel := context.WithTimeout(context.Background(), tc.parent)
			defer cancel()
			request := httptest.NewRequest(http.MethodGet, "/artifacts/"+helloDigest, nil).WithContext(ctx)
			recorder := httptest.NewRecorder()
			start := time.Now()
			g.ServeHTTP(recorder, request)
			elapsed := time.Since(start)
			budget, epsilon := 2*time.Second, 200*time.Millisecond
			if tc.parent < budget {
				budget, epsilon = tc.parent, 50*time.Millisecond
			}
			if recorder.Code != 504 || recorder.Body.String() != "{\"error\":\"retrieval_timeout\"}\n" || elapsed < budget-epsilon || elapsed > budget+epsilon {
				t.Fatalf("status=%d body=%q elapsed=%s budget=%s epsilon=%s", recorder.Code, recorder.Body.String(), elapsed, budget, epsilon)
			}
			t.Logf("elapsed=%s budget=%s epsilon=%s", elapsed, budget, epsilon)
		})
	}
}
