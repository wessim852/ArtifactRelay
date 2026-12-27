//go:build campaign

package main

import (
	"encoding/json"
	"fmt"
	"os"
	"sync"
	"time"
)

// The stress controller reads this private snapshot from tmpfs after clients
// stop. The host checks the snapshot within the monotonic cleanup window.
func observeState(g *gateway) {
	trace.Lock()
	defer trace.Unlock()
	g.shared.mu.Lock()
	active := len(g.shared.active)
	g.shared.mu.Unlock()
	pools := make(map[string][2]int, len(g.caches))
	for node, cache := range g.caches {
		stats := cache.pool.Stats()
		pools[node] = [2]int{stats.ActiveCount, stats.IdleCount}
	}
	data, err := json.Marshal(map[string]any{
		"registry": active, "requests": len(g.requests),
		"origin": len(g.fetches), "pools": pools,
	})
	if err == nil {
		if os.WriteFile("/events/state.tmp", data, 0600) == nil {
			os.Rename("/events/state.tmp", "/events/state")
		}
	}
}

var trace struct {
	sync.Mutex
	file  *os.File
	start time.Time
	count int
}

// The private build records monotonic boundaries even when a dependency never accepts a connection.
func observe(event, digest, owner string) {
	trace.Lock()
	defer trace.Unlock()
	if trace.file == nil {
		var err error
		trace.file, err = os.OpenFile("/events/trace", os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0600)
		if err != nil {
			return
		}
		trace.start = time.Now()
	}
	if trace.count > 4096 {
		return
	}
	if trace.count == 4096 {
		event = "overflow"
	}
	trace.count++
	fmt.Fprintf(trace.file, "%d %d %s %s %s\n", trace.count, time.Since(trace.start).Nanoseconds(), event, digest, owner)
}
