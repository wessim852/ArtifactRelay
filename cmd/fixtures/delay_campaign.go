//go:build campaign

package main

import (
	"os"
	"time"
)

func init() {
	switch os.Getenv("ARTIFACTRELAY_HEADER_DELAY_MS") {
	case "", "0":
	case "100":
		headerDelay = 100 * time.Millisecond
	default:
		panic("invalid campaign header delay")
	}
}
