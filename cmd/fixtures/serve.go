package main

import (
	"encoding/hex"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

func newOrigin(dir string) (http.Handler, error) {
	if err := verify(dir); err != nil {
		return nil, err
	}
	// The verified corpus must stay mounted read-only for the server's lifetime.
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		fail := func(status int, code string) {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(status)
			io.WriteString(w, `{"error":"`+code+`"}`+"\n")
		}
		if r.Method != http.MethodGet {
			w.Header().Set("Allow", "GET")
			// Do not let net/http drain a rejected method's unread body.
			w.Header().Set("Connection", "close")
			fail(http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		if r.ContentLength > 0 || len(r.TransferEncoding) > 0 {
			w.Header().Set("Connection", "close")
			fail(http.StatusRequestEntityTooLarge, "request_body_not_allowed")
			return
		}
		digest := strings.TrimPrefix(r.URL.Path, "/artifacts/")
		decoded, err := hex.DecodeString(digest)
		if !strings.HasPrefix(r.URL.Path, "/artifacts/") || len(decoded) != 32 || err != nil || hex.EncodeToString(decoded) != digest || r.URL.EscapedPath() != r.URL.Path || r.URL.RawQuery != "" || r.URL.ForceQuery {
			fail(http.StatusNotFound, "not_found")
			return
		}
		file, err := os.Open(filepath.Join(dir, digest))
		if errors.Is(err, os.ErrNotExist) {
			fail(http.StatusNotFound, "not_found")
			return
		}
		if err != nil {
			fail(http.StatusInternalServerError, "origin_unavailable")
			return
		}
		defer file.Close()
		info, err := file.Stat()
		if err != nil || !info.Mode().IsRegular() || info.Size() > 1<<20 {
			fail(http.StatusInternalServerError, "origin_unavailable")
			return
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Header().Set("Content-Length", strconv.FormatInt(info.Size(), 10))
		w.WriteHeader(http.StatusOK)
		if _, err := io.CopyN(w, file, info.Size()); err != nil {
			panic(http.ErrAbortHandler)
		}
	}), nil
}

func serve(dir string) error {
	handler, err := newOrigin(dir)
	if err != nil {
		return err
	}
	server := &http.Server{
		Addr:              ":8080",
		Handler:           handler,
		ReadHeaderTimeout: time.Second,
		WriteTimeout:      5 * time.Second,
		IdleTimeout:       5 * time.Second,
		MaxHeaderBytes:    8192,
	}
	return server.ListenAndServe()
}
