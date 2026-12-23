package main

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"sort"
)

const virtualNodes = 128

type member struct {
	ID       string `json:"id"`
	Endpoint string `json:"endpoint"`
}

type ringPoint struct {
	position [32]byte
	owner    string
}

type ring []ringPoint

func newRing(members []member) (ring, error) {
	r := make(ring, 0, len(members)*virtualNodes)
	for _, m := range members {
		for i := 0; i < virtualNodes; i++ {
			r = append(r, ringPoint{sha256.Sum256([]byte(fmt.Sprintf("node:%s:%d", m.ID, i))), m.ID})
		}
	}
	sort.Slice(r, func(i, j int) bool { return bytes.Compare(r[i].position[:], r[j].position[:]) < 0 })
	for i := 1; i < len(r); i++ {
		if r[i-1].position == r[i].position {
			return nil, fmt.Errorf("duplicate ring position")
		}
	}
	return r, nil
}

func (r ring) owner(key [32]byte) string {
	i := sort.Search(len(r), func(i int) bool { return bytes.Compare(r[i].position[:], key[:]) >= 0 })
	if i == len(r) {
		i = 0
	}
	return r[i].owner
}
