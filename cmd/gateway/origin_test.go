package main

import (
	"bufio"
	"bytes"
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

func TestGatewayArtifactBoundariesAndFailures(t *testing.T) {
	for _, tc := range []struct {
		name, body, digest string
		originStatus, want int
		code               string
	}{
		{"empty", "", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", 200, 200, ""},
		{"limit", strings.Repeat("x", 1<<20), "8f990ba0b577b51cf009ea049368c16bbda1b21e1b93be07a824758bb253c39b", 200, 200, ""},
		{"absent", "private upstream details", helloDigest, 404, 404, "artifact_not_found"},
		{"failure", "private upstream details", helloDigest, 500, 502, "origin_failure"},
		{"redirect", "", helloDigest, 302, 502, "origin_failure"},
		{"corrupt", "jello", helloDigest, 200, 502, "origin_invalid_artifact"},
		{"oversize", strings.Repeat("x", (1<<20)+1), helloDigest, 200, 502, "origin_invalid_artifact"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			attempts := 0
			origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				attempts++
				w.Header().Set("Location", "/must-not-follow")
				w.WriteHeader(tc.originStatus)
				io.WriteString(w, tc.body)
			}))
			defer origin.Close()
			g, err := newGateway(origin.URL)
			if err != nil {
				t.Fatal(err)
			}
			server := httptest.NewServer(g)
			defer server.Close()
			response, err := http.Get(server.URL + "/artifacts/" + tc.digest)
			if err != nil {
				t.Fatal(err)
			}
			body, err := io.ReadAll(response.Body)
			response.Body.Close()
			want := tc.body
			if tc.code != "" {
				want = fmt.Sprintf("{\"error\":\"%s\"}\n", tc.code)
			}
			if err != nil || response.StatusCode != tc.want || string(body) != want || attempts != 1 {
				t.Fatalf("status=%d bytes=%d error=%v attempts=%d", response.StatusCode, len(body), err, attempts)
			}
			if tc.want == 200 && response.Header.Get("Content-Length") != fmt.Sprint(len(body)) {
				t.Fatal("success must include exact Content-Length")
			}
		})
	}
}

type observedOriginConn struct {
	net.Conn
	read *atomic.Int64
}

func (c observedOriginConn) Read(p []byte) (int, error) {
	n, err := c.Conn.Read(p)
	c.read.Add(int64(n))
	return n, err
}

func TestGatewayBoundsActualOriginReads(t *testing.T) {
	for _, declared := range []bool{false, true} {
		t.Run(fmt.Sprint(declared), func(t *testing.T) {
			head := "HTTP/1.1 200 OK\r\nConnection: close\r\n"
			if declared {
				head += "Content-Length: 9223372036854775807\r\n"
			}
			head += "\r\n"
			origin := rawOrigin(t, func(c net.Conn) {
				io.WriteString(c, head)
				io.CopyN(c, strings.NewReader(strings.Repeat("x", 2<<20)), 2<<20)
			})
			g, err := newGateway(origin)
			if err != nil {
				t.Fatal(err)
			}
			var read atomic.Int64
			transport := g.client.Transport.(*http.Transport)
			dial := transport.DialContext
			transport.DialContext = func(ctx context.Context, network, address string) (net.Conn, error) {
				c, err := dial(ctx, network, address)
				if err != nil {
					return nil, err
				}
				return observedOriginConn{c, &read}, nil
			}
			server := httptest.NewServer(g)
			defer server.Close()
			response, body := rawRequest(t, server.Listener.Addr().String(), "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n", "GET")
			if response.StatusCode != 502 || string(body) != "{\"error\":\"origin_invalid_artifact\"}\n" {
				t.Fatalf("status=%d body=%q", response.StatusCode, body)
			}
			limit := int64(len(head) + (1 << 20) + 1 + 4096)
			if declared {
				limit = int64(len(head) + 4096)
			}
			if read.Load() > limit {
				t.Fatalf("wire read=%d exceeds entity limit plus native read-ahead %d", read.Load(), limit)
			}
			t.Logf("declared_oversize=%t wire_bytes_read=%d maximum=%d (includes native buffer)", declared, read.Load(), limit)
		})
	}
}

func TestGatewayFreshAttemptsIgnoreProxyAndDoNotConsumeErrorBodies(t *testing.T) {
	var attempts atomic.Int32
	var proxies atomic.Int32
	proxy := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		proxies.Add(1)
		w.WriteHeader(500)
	}))
	defer proxy.Close()
	t.Setenv("HTTP_PROXY", proxy.URL)
	t.Setenv("http_proxy", proxy.URL)
	t.Setenv("NO_PROXY", "")
	addresses := make(chan string, 3)
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		attempts.Add(1)
		addresses <- r.RemoteAddr
		w.Header().Set("Content-Length", "1000000")
		w.WriteHeader(404)
		w.(http.Flusher).Flush()
		<-r.Context().Done()
	}))
	defer origin.Close()
	g, err := newGateway(origin.URL)
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(g)
	defer server.Close()
	seen := map[string]bool{}
	for range 3 {
		response, body := rawRequest(t, server.Listener.Addr().String(), "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n", "GET")
		if response.StatusCode != 404 || string(body) != "{\"error\":\"artifact_not_found\"}\n" {
			t.Fatalf("status=%d body=%q", response.StatusCode, body)
		}
		address := <-addresses
		if seen[address] {
			t.Fatal("origin connection reused")
		}
		seen[address] = true
	}
	if attempts.Load() != 3 || proxies.Load() != 0 {
		t.Fatalf("attempts=%d proxy_requests=%d", attempts.Load(), proxies.Load())
	}
}

func rawOrigin(t *testing.T, reply func(net.Conn)) string {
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
		conn.SetDeadline(time.Now().Add(4 * time.Second))
		request, err := http.ReadRequest(bufio.NewReader(conn))
		if err != nil {
			return
		}
		request.Body.Close()
		reply(conn)
	}()
	t.Cleanup(func() {
		listener.Close()
		select {
		case <-done:
		case <-time.After(5 * time.Second):
			t.Error("controlled origin did not stop")
		}
	})
	return "http://" + listener.Addr().String()
}

func TestGatewayDoesNotDeliverBeforeVerification(t *testing.T) {
	firstBytes := make(chan struct{})
	release := make(chan struct{})
	origin := rawOrigin(t, func(conn net.Conn) {
		io.WriteString(conn, "HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhell")
		close(firstBytes)
		<-release
		io.WriteString(conn, "o")
	})
	g, err := newGateway(origin)
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(g)
	defer server.Close()
	conn, err := net.Dial("tcp", server.Listener.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	io.WriteString(conn, "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n")
	<-firstBytes
	conn.SetReadDeadline(time.Now().Add(100 * time.Millisecond))
	var first [1]byte
	n, readErr := conn.Read(first[:])
	close(release)
	if n != 0 || readErr == nil {
		t.Fatal("gateway committed a response before full verification")
	}
	conn.SetReadDeadline(time.Now().Add(time.Second))
	response, err := http.ReadResponse(bufio.NewReader(conn), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	body, err := io.ReadAll(response.Body)
	if err != nil || response.StatusCode != 200 || !bytes.Equal(body, []byte("hello")) {
		t.Fatalf("status=%d body=%q err=%v", response.StatusCode, body, err)
	}
}

func TestGatewayOriginProtocolBoundary(t *testing.T) {
	for _, tc := range []struct{ name, wire, code string }{
		{"truncated", "HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\nhello", "origin_failure"},
		{"declared_oversize", "HTTP/1.1 200 OK\r\nContent-Length: 9223372036854775807\r\n\r\n", "origin_invalid_artifact"},
		{"gzip", "HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 5\r\n\r\nhello", "origin_failure"},
		{"informational", "HTTP/1.1 103 Early Hints\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello", "origin_failure"},
		{"continue", "HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello", "origin_failure"},
		{"trailer", "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\nX-Fault: yes\r\n\r\n", "origin_failure"},
		{"lengthless", "HTTP/1.1 200 OK\r\n\r\nhello", ""},
		{"chunked", "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n", ""},
		{"identity", "HTTP/1.1 200 OK\r\nContent-Encoding: identity\r\nContent-Length: 5\r\n\r\nhello", ""},
		{"http10", "HTTP/1.0 404 Missing\r\nContent-Length: 0\r\n\r\n", "origin_failure"},
		{"invalid_length_before_absence", "HTTP/1.1 404 Missing\r\nContent-Length: bad\r\n\r\n", "origin_failure"},
		{"conflicting_lengths_before_absence", "HTTP/1.1 404 Missing\r\nContent-Length: 0\r\nContent-Length: 5\r\n\r\n", "origin_failure"},
		{"malformed_header_before_absence", "HTTP/1.1 404 Missing\r\ninvalid header\r\n\r\n", "origin_failure"},
		{"encoding_before_absence", "HTTP/1.1 404 Missing\r\nContent-Encoding: gzip\r\nContent-Length: 0\r\n\r\n", "origin_failure"},
		{"unsupported_transfer_before_absence", "HTTP/1.1 404 Missing\r\nTransfer-Encoding: gzip\r\n\r\n", "origin_failure"},
		{"announced_trailer_before_absence", "HTTP/1.1 404 Missing\r\nTransfer-Encoding: chunked\r\nTrailer: X-Fault\r\n\r\n", "origin_failure"},
		{"announced_trailer", "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nTrailer: X-Fault\r\n\r\n5\r\nhello\r\n0\r\nX-Fault: yes\r\n\r\n", "origin_failure"},
		{"switch_protocol", "HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: fault\r\n\r\n", "origin_failure"},
		{"malformed_chunk_size", "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nz\r\nhello\r\n0\r\n\r\n", "origin_failure"},
		{"truncated_chunk_terminator", "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n", "origin_failure"},
		{"truncated_head", "HTTP/1.1 200 OK\r\nContent-Length: 5\r\n", "origin_failure"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			origin := rawOrigin(t, func(c net.Conn) { io.WriteString(c, tc.wire) })
			g, err := newGateway(origin)
			if err != nil {
				t.Fatal(err)
			}
			server := httptest.NewServer(g)
			defer server.Close()
			response, body := rawRequest(t, server.Listener.Addr().String(), "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n", "GET")
			if tc.code == "" {
				if response.StatusCode != 200 || string(body) != "hello" {
					t.Fatalf("status=%d body=%q", response.StatusCode, body)
				}
			} else if response.StatusCode != 502 || string(body) != fmt.Sprintf("{\"error\":\"%s\"}\n", tc.code) {
				t.Fatalf("status=%d body=%q", response.StatusCode, body)
			}
		})
	}
}

func TestGatewayOriginURLValidation(t *testing.T) {
	for _, origin := range []string{"", "https://origin", "http://user:password@origin", "http://origin/x", "http://origin/?", "http://origin/#", "http://origin/%2f", "http://origin:0", "http://origin:65536", "http://origin:", "http:///missing"} {
		if _, err := newGateway(origin); err == nil {
			t.Errorf("accepted invalid origin %q", origin)
		}
	}
}
