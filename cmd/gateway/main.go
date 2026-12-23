package main

import (
	"fmt"
	"net"
	"os"
)

func run(args []string) error {
	if len(args) != 1 {
		return fmt.Errorf("usage: gateway config.json")
	}
	file, err := os.Open(args[0])
	if err != nil {
		return err
	}
	c, err := loadConfiguration(file)
	file.Close()
	if err != nil {
		return err
	}
	g, err := newConfiguredGateway(c)
	if err != nil {
		return err
	}
	defer g.closeCaches()
	fmt.Fprintf(os.Stderr, "configuration_fingerprint=%s membership_version=%d\n", c.fingerprint(), c.MembershipVersion)
	listener, err := net.Listen("tcp", ":8080")
	if err != nil {
		return err
	}
	return newServer(g).Serve(&boundedListener{Listener: listener, slots: make(chan struct{}, 64)})
}

func newConfiguredGateway(c configuration) (*gateway, error) {
	if err := c.validate(); err != nil {
		return nil, err
	}
	r, err := newRing(c.Members)
	if err != nil {
		return nil, err
	}
	g, err := newGateway(c.Origin)
	if err != nil {
		return nil, err
	}
	g.ring, g.caches = r, make(map[string]*redisCache, len(c.Members))
	for _, m := range c.Members {
		cache, err := newRedisCache(m.Endpoint)
		if err != nil {
			g.closeCaches()
			return nil, err
		}
		g.caches[m.ID] = cache
	}
	return g, nil
}

func (g *gateway) closeCaches() {
	for _, cache := range g.caches {
		cache.pool.Close()
	}
}

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
