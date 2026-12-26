package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync/atomic"
	"syscall"
	"testing"
	"time"
)

func TestGatewayHealthWithoutDependencies(t *testing.T) {
	g, err := newGateway("http://127.0.0.1:1")
	if err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	_, address := startProductionGateway(t, g, listener)
	checkHealth(t, address)
}

type failedFlush struct{ http.ResponseWriter }

func (failedFlush) FlushError() error { return io.ErrClosedPipe }

func TestGatewayLifecycleAdmissionRace(t *testing.T) {
	started := make(chan struct{})
	release := make(chan struct{})
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		close(started)
		select {
		case <-release:
			io.WriteString(w, "hello")
		case <-r.Context().Done():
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
	const clients = 16
	arrived := make(chan struct{}, clients+1)
	race := make(chan struct{})
	late := make(chan struct{})
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.Host {
		case "broken":
			g.ServeHTTP(failedFlush{w}, r)
		case "late":
			arrived <- struct{}{}
			<-late
			g.ServeHTTP(w, r)
		default:
			arrived <- struct{}{}
			<-race
			g.ServeHTTP(w, r)
		}
	})
	server, address := startProductionGateway(t, handler, listener)
	connect := func(host string) net.Conn {
		conn, err := net.DialTimeout("tcp", address, time.Second)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { conn.Close() })
		conn.SetDeadline(time.Now().Add(3 * time.Second))
		io.WriteString(conn, "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: "+host+"\r\n\r\n")
		return conn
	}
	connect("broken")
	select {
	case <-started:
	case <-time.After(time.Second):
		t.Fatal("origin did not start")
	}
	connections := []net.Conn{connect("late")}
	for range clients {
		connections = append(connections, connect("gateway"))
	}
	for range connections {
		select {
		case <-arrived:
		case <-time.After(time.Second):
			close(late)
			close(race)
			t.Fatal("requests did not reach handler")
		}
	}
	done := make(chan error, 1)
	go func() { done <- g.drain(server, time.Now().Add(5*time.Second)) }()
	close(race)
	waitForListenerClose(t, address, time.Now().Add(time.Second))
	close(late)
	close(release)
	for i, conn := range connections {
		response, err := http.ReadResponse(bufio.NewReader(conn), nil)
		if err != nil {
			t.Fatal(err)
		}
		body, err := io.ReadAll(response.Body)
		response.Body.Close()
		accepted := i != 0 && response.StatusCode == 200 && string(body) == "hello"
		rejected := response.StatusCode == 503 && string(body) == "{\"error\":\"gateway_draining\"}\n"
		if err != nil || !accepted && !rejected {
			t.Fatalf("admission race: %d %q %v", response.StatusCode, body, err)
		}
	}
	if err := <-done; err == nil || err.Error() != "drain=incomplete" {
		t.Fatalf("failed flush during drain: %v", err)
	}
}

func waitForListenerClose(t *testing.T, address string, deadline time.Time) {
	t.Helper()
	for {
		probe, err := net.DialTimeout("tcp", address, 20*time.Millisecond)
		if err != nil {
			return
		}
		probe.Close()
		if time.Now().After(deadline) {
			t.Fatal("listener still accepting")
		}
	}
}

func TestGatewayLifecycleForcedClose(t *testing.T) {
	started := make(chan struct{})
	canceled := make(chan struct{})
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		close(started)
		<-r.Context().Done()
		close(canceled)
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
	server, address := startProductionGateway(t, g, listener)
	conn, err := net.DialTimeout("tcp", address, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(2 * time.Second))
	io.WriteString(conn, "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\n\r\n")
	select {
	case <-started:
	case <-time.After(time.Second):
		t.Fatal("origin did not start")
	}
	// Shorten the drain window to exercise forced closure before the origin's own deadline.
	deadline := time.Now().Add(150 * time.Millisecond)
	done := make(chan error, 1)
	go func() { done <- g.drain(server, deadline) }()
	waitForListenerClose(t, address, deadline)
	for _, path := range []string{"/livez", "/readyz", "/artifacts/" + helloDigest, "/artifacts/" + strings.Repeat("0", 64)} {
		rec := httptest.NewRecorder()
		g.ServeHTTP(rec, httptest.NewRequest("GET", path, nil))
		if path == "/livez" {
			if rec.Code != 200 || rec.Body.String() != "ok\n" {
				t.Fatal("liveness failed during drain")
			}
		} else if rec.Code != 503 || rec.Body.String() != "{\"error\":\"gateway_draining\"}\n" {
			t.Fatalf("%s: %d %s", path, rec.Code, rec.Body)
		}
	}
	if err := <-done; err == nil || err.Error() != "drain=forced" || time.Now().Before(deadline) || time.Since(deadline) > time.Second {
		t.Fatalf("forced stop: %v elapsed past deadline=%s", err, time.Since(deadline))
	}
	if _, err := bufio.NewReader(conn).ReadByte(); err != io.EOF {
		t.Fatalf("forced client closure: %v", err)
	}
	select {
	case <-canceled:
	case <-time.After(time.Second):
		t.Fatal("origin connection survived forced close")
	}
	t.Logf("forced close, cleanup elapsed=%s", time.Since(deadline))
}

func startGatewayProcess(t *testing.T, config configuration) (*exec.Cmd, *bytes.Buffer) {
	t.Helper()
	binary := os.Getenv("ARTIFACTRELAY_GATEWAY_BIN")
	if binary == "" {
		t.Skip("requires isolated gateway binary at ARTIFACTRELAY_GATEWAY_BIN")
	}
	data, err := json.Marshal(config)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(t.TempDir(), "gateway.json")
	if err := os.WriteFile(path, data, 0600); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	t.Cleanup(cancel)
	cmd := exec.CommandContext(ctx, binary, path)
	logs := new(bytes.Buffer)
	cmd.Stderr = logs
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if cmd.ProcessState == nil {
			cmd.Process.Kill()
			cmd.Wait()
		}
	})
	deadline := time.Now().Add(3 * time.Second)
	for {
		conn, err := net.DialTimeout("tcp", "127.0.0.1:8080", 50*time.Millisecond)
		if err == nil {
			conn.Close()
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("gateway did not listen")
		}
		time.Sleep(10 * time.Millisecond)
	}
	checkHealth(t, "127.0.0.1:8080")
	return cmd, logs
}

func TestGatewayLifecycleCleanStop(t *testing.T) {
	config := routingConfig(t, "http://127.0.0.1:1")
	for i := range config.Members {
		config.Members[i].Endpoint = fmt.Sprintf("127.0.0.1:%d", i+1)
	}
	cmd, logs := startGatewayProcess(t, config)
	response, _ := rawRequest(t, "127.0.0.1:8080", "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\n\r\n", "GET")
	if response.StatusCode != 502 {
		t.Fatalf("combined dependency loss: %d", response.StatusCode)
	}
	checkHealth(t, "127.0.0.1:8080")
	stopGateway(t, cmd, logs)
}

func TestGatewayLifecycleStalledDelivery(t *testing.T) {
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, strings.Repeat("x", 1<<20))
	}))
	defer origin.Close()
	const digest = "8f990ba0b577b51cf009ea049368c16bbda1b21e1b93be07a824758bb253c39b"
	g, err := newGateway(origin.URL)
	if err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	server, address := startProductionGateway(t, g, smallWriteListener{listener})
	conn, err := net.DialTimeout("tcp", address, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(8 * time.Second))
	start := time.Now()
	io.WriteString(conn, "GET /artifacts/"+digest+" HTTP/1.1\r\nHost: gateway\r\n\r\n")
	response, err := http.ReadResponse(bufio.NewReader(conn), nil)
	if err != nil || response.StatusCode != 200 || response.ContentLength != 1<<20 {
		t.Fatalf("delivery setup: %v %v", response, err)
	}
	defer response.Body.Close()
	err = g.drain(server, time.Now().Add(5*time.Second))
	elapsed := time.Since(start)
	t.Logf("stalled delivery elapsed=%s result=%v", elapsed, err)
	if err == nil || elapsed < 4750*time.Millisecond || elapsed > 6*time.Second ||
		err.Error() != "drain=forced" && err.Error() != "drain=incomplete" {
		t.Fatalf("stalled stop: %v", err)
	}
	body, err := io.ReadAll(response.Body)
	if err == nil || len(body) >= 1<<20 {
		t.Fatalf("stalled response: bytes=%d err=%v", len(body), err)
	}
}

func stopGateway(t *testing.T, cmd *exec.Cmd, logs *bytes.Buffer) {
	t.Helper()
	start := time.Now()
	if err := cmd.Process.Signal(syscall.SIGTERM); err != nil {
		t.Fatal(err)
	}
	err := cmd.Wait()
	t.Logf("SIGTERM elapsed=%s logs=%s", time.Since(start), logs)
	if err != nil || time.Since(start) > 6*time.Second || !strings.Contains(logs.String(), "drain=clean") {
		t.Fatalf("clean stop: %v", err)
	}
}

func TestGatewayLifecycleDrainAndRestart(t *testing.T) {
	for _, scenario := range []string{"active", "abandoned", "crash"} {
		t.Run(scenario, func(t *testing.T) {
			var attempts atomic.Int32
			started := make(chan struct{}, 1)
			release := make(chan struct{})
			origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				attempts.Add(1)
				select {
				case started <- struct{}{}:
				default:
				}
				select {
				case <-release:
					io.WriteString(w, "hello")
				case <-r.Context().Done():
				}
			}))
			defer origin.Close()
			config := routingConfig(t, origin.URL)
			for _, member := range config.Members {
				cacheCommand(t, routingObserver(t, member.Endpoint), "DEL", helloDigest)
			}
			cmd, logs := startGatewayProcess(t, config)
			const address = "127.0.0.1:8080"
			idle, err := net.DialTimeout("tcp", address, time.Second)
			if err != nil {
				t.Fatal(err)
			}
			defer idle.Close()
			idle.SetDeadline(time.Now().Add(3 * time.Second))
			io.WriteString(idle, "GET /readyz HTTP/1.1\r\nHost: gateway\r\n\r\n")
			reader := bufio.NewReader(idle)
			ready, err := http.ReadResponse(reader, nil)
			if err != nil || ready.StatusCode != 200 {
				t.Fatalf("idle setup: %v %v", ready, err)
			}
			io.Copy(io.Discard, ready.Body)
			ready.Body.Close()
			client, err := net.DialTimeout("tcp", address, time.Second)
			if err != nil {
				t.Fatal(err)
			}
			defer client.Close()
			client.SetDeadline(time.Now().Add(3 * time.Second))
			io.WriteString(client, "GET /artifacts/"+helloDigest+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n")
			select {
			case <-started:
			case <-time.After(time.Second):
				t.Fatal("origin did not start")
			}
			if scenario == "abandoned" {
				client.Close()
			}
			start := time.Now()
			if scenario == "crash" {
				if err := cmd.Process.Kill(); err != nil {
					t.Fatal(err)
				}
			} else if err := cmd.Process.Signal(syscall.SIGTERM); err != nil {
				t.Fatal(err)
			}
			if _, err := reader.ReadByte(); err != io.EOF {
				t.Fatalf("idle connection: %v", err)
			}
			if conn, err := net.DialTimeout("tcp", address, 100*time.Millisecond); err == nil {
				conn.Close()
				t.Fatal("listener remained open")
			}
			if scenario == "crash" {
				if err := cmd.Wait(); err == nil || !cmd.ProcessState.Sys().(syscall.WaitStatus).Signaled() || strings.Contains(logs.String(), "drain=") {
					t.Fatalf("crash: %v %s", err, logs)
				}
				if _, err := http.ReadResponse(bufio.NewReader(client), nil); err == nil {
					t.Fatal("crashed request received a response")
				}
				t.Logf("SIGKILL elapsed=%s logs=%s", time.Since(start), logs)
			} else {
				close(release)
				if scenario == "active" {
					resp, err := http.ReadResponse(bufio.NewReader(client), nil)
					if err != nil {
						t.Fatal(err)
					}
					body, err := io.ReadAll(resp.Body)
					resp.Body.Close()
					if err != nil || resp.StatusCode != 200 || string(body) != "hello" {
						t.Fatalf("drained response: %d %q %v", resp.StatusCode, body, err)
					}
				}
				if err := cmd.Wait(); err != nil || !strings.Contains(logs.String(), "drain=clean") || time.Since(start) > 6*time.Second {
					t.Fatalf("drain: %v %s", err, logs)
				}
				t.Logf("SIGTERM elapsed=%s logs=%s", time.Since(start), logs)
				origin.Close()
			}
			cmd, logs = startGatewayProcess(t, config)
			if attempts.Load() != 1 {
				t.Fatal("restart replayed origin work")
			}
			if scenario == "crash" {
				close(release)
			}
			cacheRequest(t, "http://"+address, helloDigest, []byte("hello"))
			want := int32(1)
			if scenario == "crash" {
				want = 2
			}
			if attempts.Load() != want {
				t.Fatalf("origin attempts=%d want=%d", attempts.Load(), want)
			}
			t.Logf("origin attempts after restart=%d", attempts.Load())
			stopGateway(t, cmd, logs)
		})
	}
}

func checkHealth(t *testing.T, address string) {
	t.Helper()
	for _, path := range []string{"/livez", "/readyz"} {
		response, body := rawRequest(t, address, "GET "+path+" HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n\r\n", "GET")
		if response.StatusCode != 200 || string(body) != "ok\n" || response.Header.Get("Cache-Control") != "no-store" {
			t.Fatalf("%s: status=%d body=%q", path, response.StatusCode, body)
		}
	}
}
