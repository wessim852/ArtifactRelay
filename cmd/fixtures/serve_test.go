package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestOriginMetrics(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "corpus")
	if err := generate(dir); err != nil {
		t.Fatal(err)
	}
	handler, err := newOrigin(dir)
	if err != nil {
		t.Fatal(err)
	}
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, httptest.NewRequest("GET", "/artifacts/secret", nil))
	w = httptest.NewRecorder()
	handler.ServeHTTP(w, httptest.NewRequest("GET", "/metrics", nil))
	if w.Code != 200 || !strings.Contains(w.Body.String(), `artifactrelay_requests_total{route="artifact",status="404"} 1`) || strings.Contains(w.Body.String(), "secret") {
		t.Fatalf("unexpected metrics: %d", w.Code)
	}
}

func TestOriginServesVerifiedFixtureBytes(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "corpus")
	if err := generate(dir); err != nil {
		t.Fatal(err)
	}
	handler, err := newOrigin(dir)
	if err != nil {
		t.Fatal(err)
	}
	var attempts atomic.Int64
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		attempts.Add(1)
		handler.ServeHTTP(w, r)
	}))
	defer server.Close()
	client := server.Client()
	client.CheckRedirect = func(*http.Request, []*http.Request) error {
		return http.ErrUseLastResponse
	}
	data, err := os.ReadFile(filepath.Join(dir, "manifest.json"))
	if err != nil {
		t.Fatal(err)
	}
	var m manifest
	if err := json.Unmarshal(data, &m); err != nil {
		t.Fatal(err)
	}
	for _, item := range m.Artifacts {
		t.Run(strconv.Itoa(item.Index), func(t *testing.T) {
			want, err := os.ReadFile(filepath.Join(dir, item.Digest))
			if err != nil {
				t.Fatal(err)
			}
			response, err := client.Get(server.URL + "/artifacts/" + item.Digest)
			if err != nil {
				t.Fatal(err)
			}
			defer response.Body.Close()
			got, err := io.ReadAll(response.Body)
			if err != nil {
				t.Fatal(err)
			}
			if response.StatusCode != 200 || !bytes.Equal(got, want) || response.ContentLength != item.Size {
				t.Fatalf("artifact %d: status=%d length=%d bytes=%d", item.Index, response.StatusCode, response.ContentLength, len(got))
			}
			if response.Header.Get("Content-Type") != "application/octet-stream" || response.Header.Get("Cache-Control") != "no-store" {
				t.Fatalf("unexpected headers: %v", response.Header)
			}
		})
	}
	if got := attempts.Load(); got != 262 {
		t.Fatalf("got %d origin attempts, want exactly 262", got)
	}
}

func TestOriginRejectsDiscoveryAndNoncanonicalRequests(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "corpus")
	if err := generate(dir); err != nil {
		t.Fatal(err)
	}
	handler, err := newOrigin(dir)
	if err != nil {
		t.Fatal(err)
	}
	digest := "9624a43eb5b992b3bead6805ba2733b7fc48312c4df5c577aff5f726300dd668"
	for _, tc := range []struct {
		method, path, body string
		status             int
		code               string
	}{
		{"GET", "/artifacts/" + strings.Repeat("0", 64), "", 404, "not_found"},
		{"GET", "/", "", 404, "not_found"},
		{"GET", "/manifest.json", "", 404, "not_found"},
		{"GET", "/artifacts/manifest.json", "", 404, "not_found"},
		{"GET", "/artifacts/../manifest.json", "", 404, "not_found"},
		{"GET", "/artifacts/" + strings.ToUpper(digest), "", 404, "not_found"},
		{"GET", "/artifacts/" + digest[:63], "", 404, "not_found"},
		{"GET", "/artifacts/" + digest + "/", "", 404, "not_found"},
		{"GET", "/artifacts/%39" + digest[1:], "", 404, "not_found"},
		{"GET", "/artifacts/" + digest + "?source=http://example.com", "", 404, "not_found"},
		{"GET", "/artifacts/" + digest + "?", "", 404, "not_found"},
		{"POST", "/artifacts/" + digest, "upload", 405, "method_not_allowed"},
		{"HEAD", "/artifacts/" + digest, "", 405, "method_not_allowed"},
		{"GET", "/artifacts/" + digest, "body", 413, "request_body_not_allowed"},
	} {
		t.Run(tc.method+tc.path, func(t *testing.T) {
			request := httptest.NewRequest(tc.method, tc.path, strings.NewReader(tc.body))
			response := httptest.NewRecorder()
			handler.ServeHTTP(response, request)
			if response.Code != tc.status || response.Header().Get("Cache-Control") != "no-store" || response.Body.String() != `{"error":"`+tc.code+`"}`+"\n" {
				t.Fatalf("status=%d headers=%v body=%q", response.Code, response.Header(), response.Body.String())
			}
			if tc.status == 405 && response.Header().Get("Allow") != "GET" {
				t.Fatal("missing allowed method")
			}
		})
	}
	chunked := httptest.NewRequest("GET", "/artifacts/"+digest, strings.NewReader("body"))
	chunked.ContentLength = -1
	chunked.TransferEncoding = []string{"chunked"}
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, chunked)
	if response.Code != 413 || response.Header().Get("Connection") != "close" {
		t.Fatal("chunked request body was not rejected with connection closure")
	}
	t.Run("reject method without waiting for body", func(t *testing.T) {
		server := httptest.NewServer(handler)
		defer server.Close()
		connection, err := net.Dial("tcp", server.Listener.Addr().String())
		if err != nil {
			t.Fatal(err)
		}
		defer connection.Close()
		if err := connection.SetDeadline(time.Now().Add(time.Second)); err != nil {
			t.Fatal(err)
		}
		if _, err := io.WriteString(connection, "POST /artifacts/"+digest+" HTTP/1.1\r\nHost: origin\r\nContent-Length: 1\r\n\r\n"); err != nil {
			t.Fatal(err)
		}
		response, err := http.ReadResponse(bufio.NewReader(connection), nil)
		if err != nil {
			t.Fatal(err)
		}
		defer response.Body.Close()
		if response.StatusCode != 405 || !response.Close {
			t.Fatalf("status=%d close=%v", response.StatusCode, response.Close)
		}
	})
	path := filepath.Join(dir, digest)
	if err := os.Chmod(path, 0644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte("corrupted"), 0644); err != nil {
		t.Fatal(err)
	}
	if _, err := newOrigin(dir); err == nil {
		t.Fatal("origin accepted a corpus whose bytes fail verification")
	}
}

func TestOriginRefusesMissingCorpus(t *testing.T) {
	if _, err := newOrigin(t.TempDir()); err == nil {
		t.Fatal("origin accepted a corpus without its manifest")
	}
}
