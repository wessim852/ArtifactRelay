package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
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

func (c *redisCache) read(parent context.Context, digest string) ([]byte, string) {
	ctx, cancel := context.WithTimeout(parent, cacheBudget)
	defer cancel()
	conn, err := c.pool.GetContext(ctx)
	if errors.Is(err, redis.ErrPoolExhausted) {
		return nil, "pool_exhausted"
	}
	if err != nil {
		return nil, "error"
	}
	defer conn.Close()
	values, err := redis.Values(redis.DoContext(conn, ctx, "EVAL", cacheRead, 1, digest))
	if err != nil || len(values) == 0 {
		return nil, "error"
	}
	tag, err := redis.String(values[0], nil)
	if err != nil {
		return nil, "error"
	}
	if len(values) == 1 && (tag == "miss" || tag == "oversized") {
		return nil, tag
	}
	if len(values) != 2 || tag != "hit" {
		return nil, "error"
	}
	body, err := redis.Bytes(values[1], nil)
	if err != nil {
		return nil, "error"
	}
	if len(body) > artifactLimit {
		return nil, "oversized"
	}
	sum := sha256.Sum256(body)
	deadline, _ := ctx.Deadline()
	if ctx.Err() != nil || !time.Now().Before(deadline) {
		return nil, "error"
	}
	if hex.EncodeToString(sum[:]) != digest {
		return nil, "corrupt"
	}
	return body, "hit"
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
