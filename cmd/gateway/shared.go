package main

import (
	"context"
	"sync"
	"time"
)

type sharedRetrievals struct {
	mu         sync.Mutex
	draining   bool
	incomplete bool
	work       sync.WaitGroup
	active     map[string]*sharedRetrieval
}

type sharedRetrieval struct {
	cancel  context.CancelFunc
	done    chan struct{}
	body    []byte
	failure *retrievalError
}

func (s *sharedRetrievals) startLocked(digest string, load func(context.Context, string) ([]byte, *retrievalError)) (*sharedRetrieval, *retrievalError) {
	if retrieval := s.active[digest]; retrieval != nil {
		return retrieval, nil
	}
	if len(s.active) == 32 {
		return nil, &retrievalError{503, "overloaded"}
	}
	if s.active == nil {
		s.active = make(map[string]*sharedRetrieval)
	}
	// Shared work owns its lifetime even after every HTTP caller leaves.
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	retrieval := &sharedRetrieval{done: make(chan struct{}), cancel: cancel}
	s.active[digest] = retrieval
	observe("shared+", digest, "")
	s.work.Add(1)
	go func() {
		defer s.work.Done()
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
			observe("shared-", digest, "")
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
