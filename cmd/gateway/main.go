package main

import (
	"fmt"
	"net"
	"os"
)

func run(args []string) error {
	if len(args) != 1 {
		return fmt.Errorf("usage: gateway http://origin:8080")
	}
	g, err := newGateway(args[0])
	if err != nil {
		return err
	}
	listener, err := net.Listen("tcp", ":8080")
	if err != nil {
		return err
	}
	return newServer(g).Serve(&boundedListener{Listener: listener, slots: make(chan struct{}, 64)})
}

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
