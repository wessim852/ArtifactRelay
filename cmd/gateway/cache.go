package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"net"
	"time"

	"github.com/gomodule/redigo/redis"
)

const cacheBudget = 100 * time.Millisecond

const cacheRead = `#!lua flags=no-writes
local size = redis.call('STRLEN', KEYS[1])
if size > 1048576 then return {'oversized'} end
local value = redis.call('GET', KEYS[1])
if value == false then return {'miss'} end
return {'hit', value}
`

type redisCache struct {
	pool *redis.Pool
}

func newRedisCache(address string) (*redisCache, error) {
	if err := validateEndpoint(address); err != nil {
		return nil, err
	}
	dialer := &net.Dialer{Timeout: cacheBudget, FallbackDelay: -1}
	return &redisCache{pool: &redis.Pool{
		MaxActive: 8,
		MaxIdle:   8,
		Wait:      false,
		DialContext: func(ctx context.Context) (redis.Conn, error) {
			return redis.DialContext(ctx, "tcp", address,
				redis.DialContextFunc(dialer.DialContext),
				redis.DialReadTimeout(cacheBudget), redis.DialWriteTimeout(cacheBudget))
		},
	}}, nil
}

func readFailure(err error) ([]byte, string, string) {
	var network net.Error
	var server redis.Error
	switch {
	case errors.Is(err, context.DeadlineExceeded), errors.As(err, &network) && network.Timeout():
		return nil, "error", "timeout"
	case errors.As(err, &server):
		return nil, "error", "redis"
	case errors.As(err, &network), errors.Is(err, io.EOF), errors.Is(err, io.ErrUnexpectedEOF):
		return nil, "error", "connection"
	default:
		return nil, "error", "invalid_reply"
	}
}

func (c *redisCache) read(parent context.Context, digest string) ([]byte, string, string) {
	ctx, cancel := context.WithTimeout(parent, cacheBudget)
	defer cancel()
	conn, err := c.pool.GetContext(ctx)
	if errors.Is(err, redis.ErrPoolExhausted) {
		return nil, "pool_exhausted", ""
	}
	if err != nil {
		return readFailure(err)
	}
	defer conn.Close()
	values, err := redis.Values(redis.DoContext(conn, ctx, "EVAL", cacheRead, 1, digest))
	if err != nil {
		return readFailure(err)
	}
	if len(values) == 0 {
		return nil, "error", "invalid_reply"
	}
	tag, err := redis.String(values[0], nil)
	if err != nil {
		return nil, "error", "invalid_reply"
	}
	if len(values) == 1 && (tag == "miss" || tag == "oversized") {
		return nil, tag, ""
	}
	if len(values) != 2 || tag != "hit" {
		return nil, "error", "invalid_reply"
	}
	body, err := redis.Bytes(values[1], nil)
	if err != nil {
		return nil, "error", "invalid_reply"
	}
	if len(body) > artifactLimit {
		return nil, "oversized", ""
	}
	sum := sha256.Sum256(body)
	deadline, _ := ctx.Deadline()
	if ctx.Err() != nil || !time.Now().Before(deadline) {
		return nil, "error", "verification_deadline"
	}
	if hex.EncodeToString(sum[:]) != digest {
		return nil, "corrupt", ""
	}
	return body, "hit", ""
}

func (c *redisCache) write(parent context.Context, digest string, body []byte) string {
	ctx, cancel := context.WithTimeout(parent, cacheBudget)
	defer cancel()
	conn, err := c.pool.GetContext(ctx)
	if errors.Is(err, redis.ErrPoolExhausted) {
		return "pool_exhausted"
	}
	if err != nil {
		return "skipped"
	}
	defer conn.Close()
	// Verified retrieval stays successful even when the best-effort refill fails.
	reply, err := redis.String(redis.DoContext(conn, ctx, "SET", digest, body))
	if err != nil || reply != "OK" {
		return "error"
	}
	return "stored"
}
