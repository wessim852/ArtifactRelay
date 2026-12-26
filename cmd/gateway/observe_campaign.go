//go:build campaign

package main

import (
	"fmt"
	"os"
	"sync"
	"time"
)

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
