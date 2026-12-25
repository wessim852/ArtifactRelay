package main

import (
	"context"
	"sync"
	"time"
)

type sharedRetrievals struct {
	mu     sync.Mutex
	active map[string]*sharedRetrieval
}

type sharedRetrieval struct {
	done    chan struct{}
	body    []byte
	failure *retrievalError
}

func (s *sharedRetrievals) start(digest string, load func(context.Context, string) ([]byte, *retrievalError)) (*sharedRetrieval, *retrievalError) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if retrieval := s.active[digest]; retrieval != nil {
		return retrieval, nil
	}
	if len(s.active) == 32 {
		return nil, &retrievalError{503, "overloaded"}
	}
	if s.active == nil {
		s.active = make(map[string]*sharedRetrieval)
	}
	retrieval := &sharedRetrieval{done: make(chan struct{})}
	s.active[digest] = retrieval
	// Shared work owns its lifetime even after every HTTP caller leaves.
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	go func() {
		defer func() {
			if recover() != nil {
				retrieval.body, retrieval.failure = nil, &retrievalError{500, "internal_error"}
			}
			deadline, _ := ctx.Deadline()
			if ctx.Err() != nil || !time.Now().Before(deadline) {
				retrieval.body, retrieval.failure = nil, &retrievalError{504, "retrieval_timeout"}
			}
			cancel()
			s.mu.Lock()
			delete(s.active, digest)
			close(retrieval.done)
			s.mu.Unlock()
		}()
		retrieval.body, retrieval.failure = load(ctx, digest)
	}()
	return retrieval, nil
}

func (r *sharedRetrieval) wait(ctx context.Context) ([]byte, *retrievalError) {
	select {
	case <-r.done:
	case <-ctx.Done():
		return nil, &retrievalError{504, "retrieval_timeout"}
	}
	if ctx.Err() != nil {
		return nil, &retrievalError{504, "retrieval_timeout"}
	}
	return r.body, r.failure
}
