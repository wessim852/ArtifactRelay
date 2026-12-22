package main

import (
	"bufio"
	"bytes"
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

const helloDigest = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"

func TestGatewayRetrievesVerifiedArtifact(t *testing.T) {
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" || r.URL.RequestURI() != "/artifacts/"+helloDigest || r.Header.Get("Accept-Encoding") != "identity" {
			t.Errorf("unexpected origin request: %s %s %v", r.Method, r.URL, r.Header)
		}
		w.Header().Set("Content-Type", "text/plain")
		io.WriteString(w, "hello")
	}))
	defer origin.Close()
	gateway, err := newGateway(origin.URL)
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(gateway)
	defer server.Close()
	response, err := http.Get(server.URL + "/artifacts/" + helloDigest)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	body, err := io.ReadAll(response.Body)
	if err != nil || response.StatusCode != 200 || !bytes.Equal(body, []byte("hello")) {
		t.Fatalf("status=%d body=%q err=%v", response.StatusCode, body, err)
	}
	if response.Header.Get("Content-Type") != "application/octet-stream" || response.Header.Get("Content-Length") != "5" || response.Header.Get("Cache-Control") != "no-store" {
		t.Fatalf("incorrect success headers: %v", response.Header)
	}
}

func rawRequest(t *testing.T, address, wire, method string) (*http.Response, []byte) {
	t.Helper()
	conn, err := net.DialTimeout("tcp", address, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(time.Second))
	if _, err := io.WriteString(conn, wire); err != nil {
		t.Fatal(err)
	}
	response, err := http.ReadResponse(bufio.NewReader(conn), &http.Request{Method: method})
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode == http.StatusRequestHeaderFieldsTooLarge {
		// Native rejection may reset a socket with unread request bytes after its response head.
		return response, nil
	}
	body, err := io.ReadAll(response.Body)
	if err != nil {
		t.Fatal(err)
	}
	return response, body
}

func TestGatewayRejectsBeforeOriginWork(t *testing.T) {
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
	server := httptest.NewServer(g)
	defer server.Close()
	valid := "/artifacts/" + helloDigest
	for _, tc := range []struct {
		method, target, headers string
		status                  int
		code                    string
	}{
		{"GET", "/other", "", 404, "route_not_found"},
		{"GET", "/other/", "", 404, "route_not_found"},
		{"HEAD", "/other/", "", 404, "route_not_found"},
		{"POST", "/other", "", 404, "route_not_found"},
		{"GET", "/artifacts", "", 404, "route_not_found"},
		{"GET", "/artifacts/", "", 400, "invalid_digest"},
		{"GET", "/artifacts/ABC", "", 400, "invalid_digest"},
		{"GET", "/artifacts/bad\\digest", "", 400, "invalid_digest"},
		{"GET", "/artifacts/" + strings.ToUpper(helloDigest), "", 400, "invalid_digest"},
		{"GET", valid + "?", "", 400, "invalid_request_target"},
		{"POST", valid + "?x=1", "", 400, "invalid_request_target"},
		{"GET", "/%61rtifacts/" + helloDigest, "", 400, "invalid_request_target"},
		{"GET", "/artifacts//" + helloDigest, "", 400, "invalid_request_target"},
		{"GET", "/artifacts/../" + helloDigest, "", 400, "invalid_request_target"},
		{"GET", "/./artifacts/" + helloDigest, "", 400, "invalid_request_target"},
		{"GET", valid + "/", "", 400, "invalid_request_target"},
		{"GET", valid + "/extra", "", 400, "invalid_request_target"},
		{"GET", "http://example.test" + valid, "", 400, "invalid_request_target"},
		{"POST", "/artifacts/bad", "Range: bytes=0-1\r\n", 405, "method_not_allowed"},
		{"HEAD", valid, "", 405, "method_not_allowed"},
		{"HEAD", "/missing", "", 404, "route_not_found"},
		{"HEAD", valid + "?", "", 400, "invalid_request_target"},
		{"OPTIONS", valid, "", 405, "method_not_allowed"},
		{"GET", "/other?x", "Content-Length: 1\r\n", 413, "request_body_not_allowed"},
		{"HEAD", valid, "Content-Length: 1\r\n", 413, "request_body_not_allowed"},
		{"POST", valid, "Transfer-Encoding: chunked\r\n", 413, "request_body_not_allowed"},
	} {
		t.Run(tc.method+tc.target+tc.headers, func(t *testing.T) {
			wire := fmt.Sprintf("%s %s HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n%s\r\n", tc.method, tc.target, tc.headers)
			response, body := rawRequest(t, server.Listener.Addr().String(), wire, tc.method)
			want := fmt.Sprintf("{\"error\":\"%s\"}\n", tc.code)
			if tc.method == "HEAD" {
				want = ""
				if _, exists := response.Header["Content-Length"]; exists {
					t.Fatal("HEAD error must omit Content-Length")
				}
			}
			if response.StatusCode != tc.status || string(body) != want || response.Header.Get("Cache-Control") != "no-store" {
				t.Fatalf("status=%d body=%q headers=%v", response.StatusCode, body, response.Header)
			}
			if tc.status == 405 && response.Header.Get("Allow") != "GET" {
				t.Fatal("405 must advertise Allow: GET")
			}
		})
	}
	for _, header := range []string{"Range", "If-Range", "If-Match", "If-None-Match", "If-Modified-Since", "If-Unmodified-Since"} {
		t.Run(header, func(t *testing.T) {
			wire := "GET " + valid + " HTTP/1.1\r\nHost: gateway\r\nConnection: close\r\n" + header + ":\r\n\r\n"
			response, body := rawRequest(t, server.Listener.Addr().String(), wire, "GET")
			if response.StatusCode != 400 || string(body) != "{\"error\":\"unsupported_request_feature\"}\n" {
				t.Fatalf("status=%d body=%q", response.StatusCode, body)
			}
		})
	}
	if attempts.Load() != 0 {
		t.Fatalf("rejected requests caused %d origin attempts", attempts.Load())
	}
}
