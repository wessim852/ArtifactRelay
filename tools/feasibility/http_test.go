package feasibility

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/http/httptrace"
	"net/textproto"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

const originHeadLimit = 8192

func rawOrigin(t *testing.T, wire string) string {
	t.Helper()
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	done := make(chan struct{})
	go func() {
		defer close(done)
		conn, err := listener.Accept()
		if err != nil {
			return
		}
		defer conn.Close()
		_ = conn.SetDeadline(time.Now().Add(2 * time.Second))
		reader := bufio.NewReader(conn)
		for {
			line, err := reader.ReadString('\n')
			if err != nil {
				return
			}
			if line == "\r\n" {
				break
			}
		}
		_, _ = io.WriteString(conn, wire)
	}()
	t.Cleanup(func() {
		_ = listener.Close()
		select {
		case <-done:
		case <-time.After(3 * time.Second):
			t.Error("raw origin did not stop")
		}
	})
	return "http://" + listener.Addr().String()
}

func originTransport(t *testing.T) *http.Transport {
	t.Helper()
	transport := &http.Transport{
		DisableKeepAlives:      true,
		DisableCompression:     true,
		MaxResponseHeaderBytes: originHeadLimit,
	}
	t.Cleanup(transport.CloseIdleConnections)
	return transport
}

func TestOriginResponseHeadBudget(t *testing.T) {
	for _, size := range []int{originHeadLimit, originHeadLimit + 1} {
		t.Run(fmt.Sprint(size), func(t *testing.T) {
			prefix := "HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\nX-Pad: "
			wire := prefix + strings.Repeat("a", size-len(prefix)-4) + "\r\n\r\n"
			if len(wire) != size {
				t.Fatalf("fixture head has %d bytes, want %d", len(wire), size)
			}
			client := &http.Client{Transport: originTransport(t), Timeout: 2 * time.Second}
			response, err := client.Get(rawOrigin(t, wire))
			if response != nil {
				_ = response.Body.Close()
			}
			t.Logf("response_head_bytes=%d accepted=%t error=%v", size, err == nil, err)
			if size == originHeadLimit && err != nil {
				t.Fatalf("valid boundary response rejected: %v", err)
			}
			if size > originHeadLimit && err == nil {
				t.Fatal("mandatory origin response-head limit was exceeded")
			}
		})
	}
}

func TestOriginInformationalResponsesCanBeRejected(t *testing.T) {
	for _, status := range []int{100, 103} {
		t.Run(fmt.Sprint(status), func(t *testing.T) {
			wire := fmt.Sprintf("HTTP/1.1 %d Interim\r\n\r\n", status) +
				"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
			seen := false
			unsupported := errors.New("unsupported informational response")
			trace := &httptrace.ClientTrace{
				Got1xxResponse: func(code int, _ textproto.MIMEHeader) error {
					seen = true
					return unsupported
				},
			}
			ctx := httptrace.WithClientTrace(context.Background(), trace)
			request, err := http.NewRequestWithContext(ctx, http.MethodGet, rawOrigin(t, wire), nil)
			if err != nil {
				t.Fatal(err)
			}
			client := &http.Client{Transport: originTransport(t), Timeout: 2 * time.Second}
			response, err := client.Do(request)
			if response != nil {
				_ = response.Body.Close()
			}
			if !seen || err == nil {
				t.Fatalf("informational response not rejected: seen=%t error=%v", seen, err)
			}
		})
	}
}

func TestNativeRequestHeadLimitsAreFinite(t *testing.T) {
	server := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Connection", "close")
		w.WriteHeader(http.StatusOK)
	}))
	server.Config.MaxHeaderBytes = 8192
	server.Config.ReadHeaderTimeout = time.Second
	server.Start()
	t.Cleanup(server.Close)
	for _, size := range []int{512, 8192, 12288, 16384, 65536} {
		t.Run(fmt.Sprint(size), func(t *testing.T) {
			conn, err := net.DialTimeout("tcp", server.Listener.Addr().String(), time.Second)
			if err != nil {
				t.Fatal(err)
			}
			defer conn.Close()
			_ = conn.SetDeadline(time.Now().Add(2 * time.Second))
			prefix := "GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\nX-Pad: "
			wire := prefix + strings.Repeat("a", size-len(prefix)-4) + "\r\n\r\n"
			if _, err := io.WriteString(conn, wire); err != nil {
				t.Fatal(err)
			}
			response, err := http.ReadResponse(bufio.NewReader(conn), &http.Request{Method: http.MethodGet})
			if err != nil {
				t.Fatal(err)
			}
			defer response.Body.Close()
			t.Logf("request_head_bytes=%d status=%d", size, response.StatusCode)
			if size == 512 && response.StatusCode != http.StatusOK {
				t.Fatal("small valid request failed")
			}
			if size == 65536 && response.StatusCode != http.StatusRequestHeaderFieldsTooLarge {
				t.Fatal("native parser did not reject large request head")
			}
		})
	}
}

func TestDeclaredBodyCanBeRejectedWithoutDraining(t *testing.T) {
	server := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Connection", "close")
		w.WriteHeader(http.StatusRequestEntityTooLarge)
	}))
	server.Config.ReadHeaderTimeout = time.Second
	server.Start()
	t.Cleanup(server.Close)
	conn, err := net.DialTimeout("tcp", server.Listener.Addr().String(), time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(250 * time.Millisecond))
	start := time.Now()
	_, err = io.WriteString(conn, "GET / HTTP/1.1\r\nHost: localhost\r\nContent-Length: 1048576\r\n\r\n")
	if err != nil {
		t.Fatal(err)
	}
	// No body bytes are sent: draining would block this response.
	response, err := http.ReadResponse(bufio.NewReader(conn), &http.Request{Method: http.MethodGet})
	if err != nil {
		t.Fatalf("body rejection blocked: %v", err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusRequestEntityTooLarge {
		t.Fatalf("status=%d, want 413", response.StatusCode)
	}
	t.Logf("stalled_body_rejected_after=%s", time.Since(start))
}

func TestOriginBodiesCanBeBoundedAndTrailersDetected(t *testing.T) {
	const limit = 1 << 20
	for _, size := range []int{0, limit, limit + 1} {
		t.Run(fmt.Sprint(size), func(t *testing.T) {
			wire := fmt.Sprintf("HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n", size) + strings.Repeat("x", size)
			client := &http.Client{Transport: originTransport(t), Timeout: 2 * time.Second}
			response, err := client.Get(rawOrigin(t, wire))
			if err != nil {
				t.Fatal(err)
			}
			defer response.Body.Close()
			body, err := io.ReadAll(io.LimitReader(response.Body, limit+1))
			if err != nil || len(body) != size {
				t.Fatalf("bounded body bytes=%d err=%v", len(body), err)
			}
		})
	}
	for _, announced := range []bool{false, true} {
		t.Run(fmt.Sprintf("trailer_announced_%t", announced), func(t *testing.T) {
			head := "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n"
			if announced {
				head += "Trailer: X-Fault\r\n"
			}
			client := &http.Client{Transport: originTransport(t), Timeout: 2 * time.Second}
			response, err := client.Get(rawOrigin(t, head+"\r\n1\r\nx\r\n0\r\nX-Fault: yes\r\n\r\n"))
			if err != nil {
				t.Fatal(err)
			}
			defer response.Body.Close()
			if _, err := io.ReadAll(response.Body); err != nil {
				t.Fatal(err)
			}
			if response.Trailer.Get("X-Fault") != "yes" {
				t.Fatal("trailer invisible after complete bounded read")
			}
		})
	}
	client := &http.Client{Transport: originTransport(t), Timeout: 2 * time.Second}
	response, err := client.Get(rawOrigin(t, "HTTP/1.1 200 OK\r\nContent-Length: 1\r\nContent-Encoding: gzip\r\n\r\nx"))
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.Uncompressed || response.Header.Get("Content-Encoding") != "gzip" {
		t.Fatal("transport silently decoded or hid unsupported encoding")
	}
}

func TestNoOriginReuseOrReplay(t *testing.T) {
	var attempts atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		if attempts.Add(1) == 2 {
			conn, _, err := w.(http.Hijacker).Hijack()
			if err != nil {
				t.Error(err)
				return
			}
			_ = conn.Close()
			return
		}
		_, _ = io.WriteString(w, "ok")
	}))
	t.Cleanup(server.Close)
	client := &http.Client{Transport: originTransport(t), Timeout: 2 * time.Second}
	for i := 0; i < 2; i++ {
		trace := &httptrace.ClientTrace{GotConn: func(info httptrace.GotConnInfo) {
			if info.Reused {
				t.Error("origin connection reused")
			}
		}}
		req, err := http.NewRequestWithContext(httptrace.WithClientTrace(context.Background(), trace), http.MethodGet, server.URL, nil)
		if err != nil {
			t.Fatal(err)
		}
		response, err := client.Do(req)
		if response != nil {
			_, _ = io.Copy(io.Discard, response.Body)
			_ = response.Body.Close()
		}
		if (i == 0 && err != nil) || (i == 1 && err == nil) {
			t.Fatalf("attempt=%d error=%v", i, err)
		}
	}
	if attempts.Load() != 2 {
		t.Fatalf("got %d attempts for two calls", attempts.Load())
	}
}

func TestNativeHeadLimitOnPipelinedRequest(t *testing.T) {
	server := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	server.Config.MaxHeaderBytes = 8192
	server.Config.ReadHeaderTimeout = time.Second
	server.Start()
	t.Cleanup(server.Close)
	conn, err := net.DialTimeout("tcp", server.Listener.Addr().String(), time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(2 * time.Second))
	wire := "GET / HTTP/1.1\r\nHost: localhost\r\n\r\nGET / HTTP/1.1\r\nHost: localhost\r\nX-Pad: " + strings.Repeat("x", 65536) + "\r\n\r\n"
	writeDone := make(chan error, 1)
	go func() { _, err := io.WriteString(conn, wire); writeDone <- err }()
	reader := bufio.NewReader(conn)
	for _, want := range []int{http.StatusOK, http.StatusRequestHeaderFieldsTooLarge} {
		response, err := http.ReadResponse(reader, &http.Request{Method: http.MethodGet})
		if err != nil {
			t.Fatal(err)
		}
		_, _ = io.Copy(io.Discard, response.Body)
		_ = response.Body.Close()
		if response.StatusCode != want {
			t.Fatalf("pipelined status=%d want=%d", response.StatusCode, want)
		}
	}
	if err := <-writeDone; err != nil {
		t.Fatal(err)
	}
}
