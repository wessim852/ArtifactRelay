package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"net/http"
	"net/http/httptrace"
	"net/textproto"
	"net/url"
	"strconv"
	"strings"
	"time"
)

const artifactLimit = 1 << 20

type gateway struct {
	caches   map[string]*redisCache
	ring     ring
	origin   string
	client   *http.Client
	requests chan struct{}
	fetches  chan struct{}
	shared   sharedRetrievals
}

type retrievalError struct {
	status int
	code   string
}

func newGateway(rawOrigin string) (*gateway, error) {
	origin, err := url.Parse(rawOrigin)
	if err != nil || origin.Scheme != "http" || origin.Hostname() == "" || strings.HasSuffix(origin.Host, ":") || origin.User != nil || origin.RawQuery != "" || origin.ForceQuery || strings.Contains(rawOrigin, "#") || (origin.Path != "" && origin.Path != "/") || origin.RawPath != "" || origin.Opaque != "" {
		return nil, errors.New("origin must be one HTTP base URL without credentials, query, fragment or path")
	}
	if port := origin.Port(); port != "" {
		n, err := strconv.Atoi(port)
		if err != nil || n < 1 || n > 65535 {
			return nil, errors.New("origin port must be between 1 and 65535")
		}
	}
	return &gateway{
		origin:   "http://" + origin.Host,
		requests: make(chan struct{}, 32),
		fetches:  make(chan struct{}, 4),
		client: &http.Client{
			Transport: &http.Transport{
				DialContext:            originDialer(),
				DisableKeepAlives:      true,
				DisableCompression:     true,
				MaxResponseHeaderBytes: 8192,
			},
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
	}, nil
}

func (g *gateway) admit(digest string) (*sharedRetrieval, *retrievalError) {
	g.shared.mu.Lock()
	defer g.shared.mu.Unlock()
	if g.shared.draining {
		return nil, &retrievalError{503, "gateway_draining"}
	}
	select {
	case g.requests <- struct{}{}:
	default:
		return nil, &retrievalError{503, "overloaded"}
	}
	retrieval, failure := g.shared.startLocked(digest, g.retrieveArtifact)
	if failure != nil {
		<-g.requests
		return nil, failure
	}
	g.shared.work.Add(1)
	return retrieval, nil
}

func (g *gateway) retrieveArtifact(ctx context.Context, digest string) ([]byte, *retrievalError) {
	var cache *redisCache
	var owner string
	if len(g.ring) != 0 {
		decoded, err := hex.DecodeString(digest)
		if err != nil || len(decoded) != 32 {
			return nil, &retrievalError{500, "internal_error"}
		}
		owner = g.ring.owner([32]byte(decoded))
		cache = g.caches[owner]
	}
	if cache != nil {
		observe("read+", digest, owner)
		body, ok := cache.read(ctx, digest)
		observe("read-", digest, owner)
		if ok {
			observe("hit", digest, owner)
			return body, nil
		}
	}
	body, failure := g.retrieveOrigin(ctx, digest)
	if failure == nil && cache != nil {
		observe("write+", digest, owner)
		cache.write(ctx, digest, body)
		observe("write-", digest, owner)
	}
	return body, failure
}

func (g *gateway) retrieveOrigin(ctx context.Context, digest string) ([]byte, *retrievalError) {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	select {
	case g.fetches <- struct{}{}:
		defer func() { <-g.fetches }()
	default:
		observe("rejected", digest, "")
		return nil, &retrievalError{503, "overloaded"}
	}
	trace := &httptrace.ClientTrace{
		Got1xxResponse: func(int, textproto.MIMEHeader) error { return errors.New("informational origin response") },
		ConnectStart:   func(_, _ string) { observe("dial", digest, "") },
	}
	req, err := http.NewRequestWithContext(httptrace.WithClientTrace(ctx, trace), http.MethodGet, g.origin+"/artifacts/"+digest, nil)
	if err != nil {
		return nil, &retrievalError{500, "internal_error"}
	}
	req.Header.Set("Accept-Encoding", "identity")
	observe("origin+", digest, "")
	defer observe("origin-", digest, "")
	response, err := g.client.Do(req)
	if err != nil {
		return nil, originError(ctx, err)
	}
	defer response.Body.Close()
	encoding := response.Header.Values("Content-Encoding")
	if response.Proto != "HTTP/1.1" || len(response.Trailer) != 0 || len(encoding) > 1 || (len(encoding) == 1 && !strings.EqualFold(encoding[0], "identity")) {
		return nil, &retrievalError{502, "origin_failure"}
	}
	if response.StatusCode == http.StatusNotFound {
		return nil, &retrievalError{404, "artifact_not_found"}
	}
	if response.StatusCode != http.StatusOK {
		return nil, &retrievalError{502, "origin_failure"}
	}
	if response.ContentLength > artifactLimit {
		return nil, &retrievalError{502, "origin_invalid_artifact"}
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, artifactLimit+1))
	if len(body) > artifactLimit {
		return nil, &retrievalError{502, "origin_invalid_artifact"}
	}
	if err != nil {
		return nil, originError(ctx, err)
	}
	if len(response.Trailer) != 0 {
		return nil, &retrievalError{502, "origin_failure"}
	}
	sum := sha256.Sum256(body)
	if err := ctx.Err(); err != nil {
		return nil, originError(ctx, err)
	}
	if hex.EncodeToString(sum[:]) != digest {
		return nil, &retrievalError{502, "origin_invalid_artifact"}
	}
	return body, nil
}

func originError(ctx context.Context, err error) *retrievalError {
	if errors.Is(err, errOverloaded) {
		return &retrievalError{503, "overloaded"}
	}
	if errors.Is(ctx.Err(), context.DeadlineExceeded) || errors.Is(err, context.DeadlineExceeded) {
		return &retrievalError{504, "retrieval_timeout"}
	}
	return &retrievalError{502, "origin_failure"}
}

func fail(w http.ResponseWriter, r *http.Request, status int, code string) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Del("Content-Length")
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if r.Method != http.MethodHead {
		io.WriteString(w, `{"error":"`+code+`"}`+"\n")
	}
}

func (g *gateway) ServeHTTP(writer http.ResponseWriter, r *http.Request) {
	w := &responseState{ResponseWriter: writer}
	defer func() {
		if recovered := recover(); recovered != nil {
			if recovered == http.ErrAbortHandler || w.committed {
				panic(http.ErrAbortHandler)
			}
			fail(w, r, 500, "internal_error")
		}
	}()
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	deadline, _ := ctx.Deadline()
	controller := http.NewResponseController(w)
	if err := controller.SetWriteDeadline(deadline); err != nil && !errors.Is(err, http.ErrNotSupported) {
		panic(http.ErrAbortHandler)
	}
	w.Header().Set("Cache-Control", "no-store")
	if r.ContentLength > 0 || len(r.TransferEncoding) != 0 {
		// Closing prevents net/http from draining a rejected, possibly stalled body.
		w.Header().Set("Connection", "close")
		fail(w, r, 413, "request_body_not_allowed")
		return
	}
	p := r.URL.Path
	if r.RequestURI != p || strings.Contains(p, "//") || strings.Contains(p+"/", "/./") || strings.Contains(p+"/", "/../") {
		fail(w, r, 400, "invalid_request_target")
		return
	}
	if r.Method == http.MethodGet && (p == "/livez" || p == "/readyz") {
		g.shared.mu.Lock()
		draining := g.shared.draining
		g.shared.mu.Unlock()
		if p == "/readyz" && draining {
			fail(w, r, 503, "gateway_draining")
			return
		}
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		io.WriteString(w, "ok\n")
		return
	}
	if !strings.HasPrefix(p, "/artifacts/") {
		fail(w, r, 404, "route_not_found")
		return
	}
	digest := strings.TrimPrefix(p, "/artifacts/")
	if strings.Contains(digest, "/") {
		fail(w, r, 400, "invalid_request_target")
		return
	}
	if r.Method != http.MethodGet {
		w.Header().Set("Allow", "GET")
		fail(w, r, 405, "method_not_allowed")
		return
	}
	decoded, err := hex.DecodeString(digest)
	if len(digest) != 64 || err != nil || hex.EncodeToString(decoded) != digest {
		fail(w, r, 400, "invalid_digest")
		return
	}
	for _, header := range []string{"Range", "If-Range", "If-Match", "If-None-Match", "If-Modified-Since", "If-Unmodified-Since"} {
		if _, exists := r.Header[header]; exists {
			fail(w, r, 400, "unsupported_request_feature")
			return
		}
	}
	retrieval, failure := g.admit(digest)
	if failure != nil {
		fail(w, r, failure.status, failure.code)
		return
	}
	defer g.shared.work.Done()
	defer func() { <-g.requests }()
	observe("request+", digest, "")
	defer observe("request-", digest, "")
	body, failure := retrieval.wait(ctx)
	if ctx.Err() != nil {
		fail(w, r, 504, "retrieval_timeout")
		return
	}
	if failure != nil {
		fail(w, r, failure.status, failure.code)
		return
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Header().Set("Content-Length", strconv.Itoa(len(body)))
	w.WriteHeader(http.StatusOK)
	_, err = w.Write(body)
	if err == nil {
		// net/http otherwise flushes small responses after the handler returns.
		err = controller.Flush()
		if errors.Is(err, http.ErrNotSupported) {
			return
		}
	}
	if err != nil {
		g.shared.mu.Lock()
		g.shared.incomplete = g.shared.draining
		g.shared.mu.Unlock()
		panic(http.ErrAbortHandler)
	}
}
