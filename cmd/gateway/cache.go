package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"net"
	"strconv"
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
	host, port, err := net.SplitHostPort(address)
	n, portErr := strconv.Atoi(port)
	if err != nil || host == "" || portErr != nil || n < 1 || n > 65535 {
		return nil, errors.New("cache must be one host:port address")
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

func (c *redisCache) read(parent context.Context, digest string) ([]byte, bool) {
	ctx, cancel := context.WithTimeout(parent, cacheBudget)
	defer cancel()
	conn, err := c.pool.GetContext(ctx)
	if err != nil {
		return nil, false
	}
	defer conn.Close()
	values, err := redis.Values(redis.DoContext(conn, ctx, "EVAL", cacheRead, 1, digest))
	if err != nil || len(values) != 2 {
		return nil, false
	}
	tag, err := redis.String(values[0], nil)
	if err != nil || tag != "hit" {
		return nil, false
	}
	body, err := redis.Bytes(values[1], nil)
	if err != nil || len(body) > artifactLimit {
		return nil, false
	}
	sum := sha256.Sum256(body)
	deadline, _ := ctx.Deadline()
	if ctx.Err() != nil || !time.Now().Before(deadline) || hex.EncodeToString(sum[:]) != digest {
		return nil, false
	}
	return body, true
}

func (c *redisCache) write(parent context.Context, digest string, body []byte) {
	ctx, cancel := context.WithTimeout(parent, cacheBudget)
	defer cancel()
	conn, err := c.pool.GetContext(ctx)
	if err != nil {
		return
	}
	defer conn.Close()
	// Verified retrieval stays successful even when the best-effort refill fails.
	_, _ = redis.DoContext(conn, ctx, "SET", digest, body)
}
