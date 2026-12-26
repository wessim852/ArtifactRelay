package main

import (
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

type stalledScrape struct {
	*httptest.ResponseRecorder
	entered chan struct{}
	release chan struct{}
}

func (w *stalledScrape) Write(data []byte) (int, error) {
	select {
	case <-w.entered:
	default:
		close(w.entered)
	}
	<-w.release
	return w.ResponseRecorder.Write(data)
}

func TestRetrievalDuringSaturatedScrape(t *testing.T) {
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, "hello") }))
	defer origin.Close()
	g, err := newGateway(origin.URL)
	if err != nil {
		t.Fatal(err)
	}
	stalled := &stalledScrape{httptest.NewRecorder(), make(chan struct{}), make(chan struct{})}
	done := make(chan struct{})
	go func() { defer close(done); g.ServeHTTP(stalled, httptest.NewRequest("GET", "/metrics", nil)) }()
	defer func() { close(stalled.release); <-done }()
	select {
	case <-stalled.entered:
	case <-time.After(time.Second):
		t.Fatal("scrape did not start")
	}
	w := httptest.NewRecorder()
	g.ServeHTTP(w, httptest.NewRequest("GET", "/metrics", nil))
	if w.Code != 503 {
		t.Fatalf("second scrape returned %d", w.Code)
	}
	w = httptest.NewRecorder()
	g.ServeHTTP(w, httptest.NewRequest("GET", "/artifacts/"+helloDigest, nil))
	if w.Code != 200 || w.Body.String() != "hello" {
		t.Fatal("retrieval failed during saturated scrape")
	}
}

func TestFullRegistrySampleBudget(t *testing.T) {
	file, err := os.Open("../../config/gateway.json")
	if err != nil {
		t.Fatal(err)
	}
	defer file.Close()
	c, err := loadConfiguration(file)
	if err != nil {
		t.Fatal(err)
	}
	c.Members = nil
	for i := range 16 {
		c.Members = append(c.Members, member{fmt.Sprintf("node_%d", i), fmt.Sprintf("node-%d:6379", i)})
	}
	g, err := newConfiguredGateway(c)
	if err != nil {
		t.Fatal(err)
	}
	defer g.closeCaches()
	w := httptest.NewRecorder()
	g.ServeHTTP(w, httptest.NewRequest("GET", "/metrics", nil))
	samples := 0
	for _, line := range strings.Split(w.Body.String(), "\n") {
		if line != "" && !strings.HasPrefix(line, "#") {
			samples++
		}
	}
	t.Logf("16 members, %d samples", samples)
	if w.Code != 200 || samples > 2000 || strings.Count(w.Body.String(), "artifactrelay_cache_total{") != 160 {
		t.Fatalf("status %d, samples %d", w.Code, samples)
	}
}

func TestRetrievalMetrics(t *testing.T) {
	origin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, "hello")
	}))
	defer origin.Close()
	g, err := newGateway(origin.URL)
	if err != nil {
		t.Fatal(err)
	}
	get := func(path string, status int) string {
		w := httptest.NewRecorder()
		g.ServeHTTP(w, httptest.NewRequest("GET", path, nil))
		if w.Code != status {
			t.Fatalf("got %d, want %d", w.Code, status)
		}
		return w.Body.String()
	}
	get("/artifacts/"+helloDigest, 200)
	get("/artifacts/"+strings.Repeat("0", 64), 502)
	get("/artifacts/secret", 400)
	data := get("/metrics", 200)
	for _, line := range []string{
		`artifactrelay_requests_total{route="artifact",status="200"} 1`,
		`artifactrelay_requests_total{route="artifact",status="502"} 1`,
		`artifactrelay_outcomes_total{outcome="origin_invalid_artifact",route="artifact"} 1`,
		`artifactrelay_origin_attempts_total 2`,
		`artifactrelay_integrity_failures_total{source="origin"} 1`,
		`artifactrelay_bytes_total{direction="delivered"} 5`,
		`artifactrelay_active{work="origin"} 0`,
	} {
		if !strings.Contains(data, line+"\n") {
			t.Errorf("missing %s", line)
		}
	}
	if !strings.Contains(data, "go_goroutines ") || !strings.Contains(data, "process_resident_memory_bytes ") {
		t.Fatal("missing base collectors")
	}
	if strings.Contains(data, helloDigest) || strings.Contains(data, "secret") {
		t.Fatal("unbounded label")
	}
}
