package httpserver

import (
	"net"
	"sync"
)

type Conn struct {
	net.Conn
	once    sync.Once
	Release func()
}

func (c *Conn) Close() error {
	err := c.Conn.Close()
	c.once.Do(c.Release)
	return err
}

type boundedListener struct {
	net.Listener
	slots    chan struct{}
	onReject func()
}

func (l *boundedListener) Accept() (net.Conn, error) {
	for {
		conn, err := l.Listener.Accept()
		if err != nil {
			return nil, err
		}
		select {
		case l.slots <- struct{}{}:
			return &Conn{Conn: conn, Release: func() { <-l.slots }}, nil
		default:
			if l.onReject != nil {
				l.onReject()
			}
			conn.Close()
		}
	}
}

func Bounded(listener net.Listener, capacity int, onReject func()) net.Listener {
	return &boundedListener{Listener: listener, slots: make(chan struct{}, capacity), onReject: onReject}
}
