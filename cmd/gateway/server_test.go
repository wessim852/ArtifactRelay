package main

import (
	"artifactrelay/internal/httpserver"
	"bufio"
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

func TestGatewayOriginCapacityAndCleanup(t *testing.T) {
	started := make(chan struct{}, 8)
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
	released := false
	defer func() {
		if !released {
			close(release)
		}
	}()
	g, err := newGateway(origin.URL)
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(g)
	defer server.Close()
	var clients []net.Conn
	for i := range 4 {
		conn, err := net.Dial("tcp", server.Listener.Addr().String())
		if err != nil {
			t.Fatal(err)
		}
		clients = append(clients, conn)
		defer conn.Close()
		io.WriteString(conn, fmt.Sprintf("GET /artifacts/%064x HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n", i))
		select {
		case <-started:
		case <-time.After(time.Second):
			t.Fatal("origin request did not start")
		}
	}
	start := time.Now()
	response, body := rawRequest(t, server.Listener.Addr().String(), "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n", "GET")
	if response.StatusCode != 503 || string(body) != "{\"error\":\"overloaded\"}\n" || attempts.Load() != 4 || time.Since(start) > 250*time.Millisecond {
		t.Fatalf("status=%d body=%q attempts=%d", response.StatusCode, body, attempts.Load())
	}
	// Abandonment releases the client slot, but shared origin work stays bounded and active.
	clients[0].Close()
	waitForRequests(t, g, 3)
	response, body = rawRequest(t, server.Listener.Addr().String(), "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n", "GET")
	if response.StatusCode != 503 || attempts.Load() != 4 {
		t.Fatalf("abandoned origin work released early: status=%d body=%q attempts=%d", response.StatusCode, body, attempts.Load())
	}
	release <- struct{}{}
	deadline := time.Now().Add(time.Second)
	for len(g.fetches) != 3 {
		if time.Now().After(deadline) {
			t.Fatalf("origin permit not released on completion: active=%d", len(g.fetches))
		}
		time.Sleep(time.Millisecond)
	}
	// A fresh digest can now use the released slot and still verifies normally.
	result := make(chan struct{})
	go func() {
		defer close(result)
		response, err := http.Get(server.URL + "/artifacts/" + helloDigest)
		if err != nil {
			t.Error(err)
			return
		}
		defer response.Body.Close()
		body, err := io.ReadAll(response.Body)
		if err != nil || response.StatusCode != 200 || string(body) != "hello" {
			t.Errorf("released capacity: status=%d body=%q err=%v", response.StatusCode, body, err)
		}
	}()
	select {
	case <-started:
	case <-time.After(time.Second):
		t.Fatal("released origin capacity was not reusable")
	}
	close(release)
	released = true
	<-result
}

func TestGatewayOriginDeadline(t *testing.T) {
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Length", "5")
		io.WriteString(w, "hell")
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
	start := time.Now()
	response, err := http.Get(server.URL + "/artifacts/" + helloDigest)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	body, err := io.ReadAll(response.Body)
	elapsed := time.Since(start)
	if err != nil || response.StatusCode != 504 || string(body) != "{\"error\":\"retrieval_timeout\"}\n" || elapsed < 1800*time.Millisecond || elapsed > 2200*time.Millisecond {
		t.Fatalf("status=%d body=%q err=%v elapsed=%s", response.StatusCode, body, err, elapsed)
	}
	t.Logf("origin stalled-body timeout: %s", elapsed)
}

func startProductionGateway(t *testing.T, g http.Handler, listener net.Listener) (*http.Server, string) {
	t.Helper()
	server := newServer(g)
	done := make(chan error, 1)
	go func() { done <- server.Serve(httpserver.Bounded(listener, 64, nil)) }()
	t.Cleanup(func() {
		server.Close()
		if err := <-done; err != http.ErrServerClosed {
			t.Errorf("gateway serve: %v", err)
		}
	})
	return server, listener.Addr().String()
}

func TestGatewayNativeSocketAndHeaderLimits(t *testing.T) {
	g, err := newGateway("http://127.0.0.1:1")
	if err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	server := newServer(g)
	accepted := make(chan struct{}, 64)
	idle := make(chan struct{}, 32)
	closed := make(chan struct{}, 64)
	server.ConnState = func(_ net.Conn, state http.ConnState) {
		if state == http.StateNew {
			accepted <- struct{}{}
		} else if state == http.StateIdle {
			idle <- struct{}{}
		} else if state == http.StateClosed {
			closed <- struct{}{}
		}
	}
	done := make(chan error, 1)
	go func() {
		done <- server.Serve(httpserver.Bounded(listener, 64, g.metrics.rejections.WithLabelValues("inbound_socket").Inc))
	}()
	defer func() { server.Close(); <-done }()
	var clients []net.Conn
	for i := range 64 {
		conn, err := net.Dial("tcp", listener.Addr().String())
		if err != nil {
			t.Fatal(err)
		}
		clients = append(clients, conn)
		defer conn.Close()
		select {
		case <-accepted:
		case <-time.After(time.Second):
			t.Fatal("accepted socket not observed")
		}
		if i < 32 {
			io.WriteString(conn, "GET /unknown HTTP/1.1\r\nHost: gateway\r\n\r\n")
			response, err := http.ReadResponse(bufio.NewReader(conn), nil)
			if err != nil || response.StatusCode != 404 {
				t.Fatalf("keep-alive response: %v %v", response, err)
			}
			io.Copy(io.Discard, response.Body)
			response.Body.Close()
			select {
			case <-idle:
			case <-time.After(time.Second):
				t.Fatal("idle socket not observed")
			}
		} else {
			io.WriteString(conn, "GET /artifacts/")
		}
	}
	start := time.Now()
	conn, err := net.Dial("tcp", listener.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	conn.SetReadDeadline(start.Add(250 * time.Millisecond))
	io.WriteString(conn, "GET /readyz HTTP/1.1\r\nHost: gateway\r\n\r\n")
	var b [1]byte
	n, err := conn.Read(b[:])
	conn.Close()
	if n != 0 || err == nil || time.Since(start) > 250*time.Millisecond {
		t.Fatal("65th socket was not closed")
	}
	metrics := httptest.NewRecorder()
	g.ServeHTTP(metrics, httptest.NewRequest("GET", "/metrics", nil))
	if !strings.Contains(metrics.Body.String(), `artifactrelay_rejections_total{stage="inbound_socket"} 1`) {
		t.Fatal("missing socket rejection")
	}
	if timeout, ok := err.(net.Error); ok && timeout.Timeout() {
		t.Fatal("65th socket waited instead of closing")
	}
	for _, client := range clients {
		client.Close()
	}
	for range 64 {
		select {
		case <-closed:
		case <-time.After(time.Second):
			t.Fatal("closed inbound socket retained capacity")
		}
	}
	for _, size := range []int{512, 8192, 12288, 16384} {
		prefix := "GET /unknown HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\nX-Pad: "
		wire := prefix + strings.Repeat("x", size-len(prefix)-4) + "\r\n\r\n"
		response, _ := rawRequest(t, listener.Addr().String(), wire, "GET")
		want := 404
		if size >= 16384 {
			want = 431
		}
		if response.StatusCode != want {
			t.Fatalf("head_bytes=%d status=%d want=%d", size, response.StatusCode, want)
		}
		t.Logf("native request head: bytes=%d status=%d", size, response.StatusCode)
	}
}

type smallWriteListener struct{ net.Listener }

func (l smallWriteListener) Accept() (net.Conn, error) {
	conn, err := l.Listener.Accept()
	if err == nil {
		conn.(*net.TCPConn).SetWriteBuffer(1024)
	}
	return conn, err
}

func TestGatewayRequestAdmissionHeldThroughDelivery(t *testing.T) {
	var attempts atomic.Int32
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		attempts.Add(1)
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
	_, address := startProductionGateway(t, g, smallWriteListener{listener})
	request := "GET /artifacts/8f990ba0b577b51cf009ea049368c16bbda1b21e1b93be07a824758bb253c39b HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n"
	for range 32 {
		conn, err := net.Dial("tcp", address)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { conn.Close() })
		conn.SetDeadline(time.Now().Add(time.Second))
		io.WriteString(conn, request)
		response, err := http.ReadResponse(bufio.NewReader(conn), nil)
		if err != nil || response.StatusCode != 200 {
			t.Fatalf("slow delivery headers: %v %v", response, err)
		}
		// Leave every body unread to hold the admitted slot through delivery.
	}
	before := attempts.Load()
	start := time.Now()
	response, body := rawRequest(t, address, request, "GET")
	if response.StatusCode != 503 || string(body) != "{\"error\":\"overloaded\"}\n" || time.Since(start) > 250*time.Millisecond || attempts.Load() != before {
		t.Fatalf("33rd admitted request: status=%d body=%q", response.StatusCode, body)
	}
	t.Log("32 slow deliveries held their slots; request 33 rejected immediately")
}

func TestGatewayUnexpectedFailureAndCommittedFailure(t *testing.T) {
	for _, committed := range []bool{false, true} {
		t.Run(fmt.Sprint(committed), func(t *testing.T) {
			g, err := newGateway("http://127.0.0.1:1")
			if err != nil {
				t.Fatal(err)
			}
			g.client.Transport = panicTransport{}
			server := httptest.NewServer(g)
			defer server.Close()
			if committed {
				// A writer failure after the 200 must abort rather than append error JSON.
				origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { io.WriteString(w, "hello") }))
				defer origin.Close()
				g, err = newGateway(origin.URL)
				if err != nil {
					t.Fatal(err)
				}
				recorder := httptest.NewRecorder()
				writer := &failingWriter{ResponseWriter: recorder}
				func() {
					defer func() {
						if recover() != http.ErrAbortHandler {
							t.Error("committed failure must abort")
						}
					}()
					g.ServeHTTP(writer, httptest.NewRequest("GET", "/artifacts/"+helloDigest, nil))
				}()
				if recorder.Code != 200 || recorder.Body.Len() != 0 {
					t.Fatal("committed transfer was replaced")
				}
				return
			}
			response, body := rawRequest(t, server.Listener.Addr().String(), "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n", "GET")
			if response.StatusCode != 500 || string(body) != "{\"error\":\"internal_error\"}\n" {
				t.Fatalf("status=%d body=%q", response.StatusCode, body)
			}
		})
	}
}

type panicTransport struct{}

func (panicTransport) RoundTrip(*http.Request) (*http.Response, error) { panic("private details") }

type failingWriter struct{ http.ResponseWriter }

func (*failingWriter) Write([]byte) (int, error) { return 0, io.ErrClosedPipe }

func TestGatewaySlowClientAndIncomingTimeouts(t *testing.T) {
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, helloDigest) {
			io.WriteString(w, "hello")
		} else {
			io.WriteString(w, strings.Repeat("x", 1<<20))
		}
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
	_, address := startProductionGateway(t, g, smallWriteListener{listener})
	dial := func() net.Conn {
		conn, err := net.Dial("tcp", address)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { conn.Close() })
		return conn
	}
	header := dial()
	io.WriteString(header, "GET /artifacts/")
	header.SetReadDeadline(time.Now().Add(1800 * time.Millisecond))
	idle := dial()
	io.WriteString(idle, "GET /unknown HTTP/1.1\r\nHost: gateway\r\n\r\n")
	idleReader := bufio.NewReader(idle)
	response, err := http.ReadResponse(idleReader, nil)
	if err != nil {
		t.Fatal(err)
	}
	io.Copy(io.Discard, response.Body)
	response.Body.Close()
	slow := dial()
	io.WriteString(slow, "GET /artifacts/8f990ba0b577b51cf009ea049368c16bbda1b21e1b93be07a824758bb253c39b HTTP/1.1\r\nHost: gateway\r\n\r\n")
	slowResponse, err := http.ReadResponse(bufio.NewReader(slow), nil)
	if err != nil || slowResponse.StatusCode != 200 {
		t.Fatalf("slow response: %v %v", slowResponse, err)
	}
	start := time.Now()
	headerReply, err := io.ReadAll(header)
	if err != nil || (len(headerReply) > 0 && !strings.HasPrefix(string(headerReply), "HTTP/1.1 400")) {
		t.Fatalf("native header timeout: reply=%q err=%v", headerReply, err)
	}
	idle.SetReadDeadline(start.Add(6500 * time.Millisecond))
	if _, err := idleReader.ReadByte(); err == nil {
		t.Fatal("unexpected idle connection data")
	} else if timeout, ok := err.(net.Error); ok && timeout.Timeout() {
		t.Fatal("five-second idle timeout not enforced")
	}
	// Reading only after the deadline keeps this transfer blocked on the socket.
	time.Sleep(150 * time.Millisecond)
	slow.SetReadDeadline(time.Now().Add(time.Second))
	body, readErr := io.ReadAll(slowResponse.Body)
	slowResponse.Body.Close()
	if readErr == nil || len(body) >= 1<<20 || strings.Contains(string(body), `{"error"`) {
		t.Fatalf("committed slow transfer was not terminated: bytes=%d err=%v", len(body), readErr)
	}
	partialBytes := len(body)
	response, body = rawRequest(t, address, "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n", "GET")
	if response.StatusCode != 200 || string(body) != "hello" {
		t.Fatal("gateway did not recover after timeout cleanup")
	}
	t.Logf("header/idle/blocked-delivery timeouts enforced; elapsed=%s partial_body=%d", time.Since(start), partialBytes)
}
