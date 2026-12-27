package main

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"slices"
	"testing"
)

func TestRingBoundaries(t *testing.T) {
	var low, middle, high [32]byte
	low[0], middle[0], high[0] = 10, 128, 200
	var beyond [32]byte
	beyond[0] = 255
	r := ring{{position: low, owner: "a"}, {position: high, owner: "b"}}
	for _, tc := range []struct {
		key  [32]byte
		want string
	}{
		{[32]byte{}, "a"}, {low, "a"}, {middle, "b"}, {high, "b"}, {beyond, "a"},
	} {
		if got := r.owner(tc.key); got != tc.want {
			t.Fatalf("owner(%x)=%s, want %s", tc.key, got, tc.want)
		}
	}
}

func TestRingMembershipProperties(t *testing.T) {
	members := []member{{"cache-a", "a:6379"}, {"cache-b", "b:6379"}, {"cache-c", "c:6379"}}
	r, err := newRing(members)
	if err != nil {
		t.Fatal(err)
	}
	if len(r) != 384 {
		t.Fatalf("points=%d", len(r))
	}
	for _, tc := range []struct{ value, owner string }{{"", "cache-a"}, {"hello", "cache-b"}, {"world", "cache-c"}} {
		// Golden owners are computed independently by the Python bisect oracle in tools/routing_checks.py.
		if got := r.owner(sha256.Sum256([]byte(tc.value))); got != tc.owner {
			t.Errorf("%q owner=%s, want %s", tc.value, got, tc.owner)
		}
	}
	found := false
	for _, p := range r {
		if hex.EncodeToString(p.position[:]) == "cd805e54c77c8b75b9606b1d7ef8db44f5fc70214820805a01d3ebf7c8712dab" {
			found = p.owner == "cache-a"
		}
	}
	if !found {
		t.Fatal("missing independently computed node:cache-a:0 position")
	}
	reordered := slices.Clone(members)
	slices.Reverse(reordered)
	permuted, err := newRing(reordered)
	if err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(r, permuted) {
		t.Fatal("list order changed positions")
	}
	updated := slices.Clone(members)
	updated[0].Endpoint = "changed:1234"
	relocated, err := newRing(updated)
	if err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(r, relocated) {
		t.Fatal("endpoint changed positions")
	}
	extended := append(slices.Clone(members), member{"cache-d", "d:6379"})
	four, err := newRing(extended)
	if err != nil {
		t.Fatal(err)
	}
	restored, err := newRing(extended[:len(extended)-1])
	if err != nil {
		t.Fatal(err)
	}
	counts, fourCounts := map[string]int{}, map[string]int{}
	moved, removed, moduloMoved := 0, 0, 0
	for i := 0; i < 10000; i++ {
		key := sha256.Sum256([]byte(fmt.Sprintf("artifactrelay-routing-seed-1000:%d", i)))
		before, after := r.owner(key), four.owner(key)
		if before != permuted.owner(key) || before != restored.owner(key) {
			t.Fatalf("unstable ownership for %x", key)
		}
		counts[before]++
		fourCounts[after]++
		if before != after {
			moved++
			if after != "cache-d" {
				t.Fatal("addition moved key to existing member")
			}
		}
		if after != restored.owner(key) {
			removed++
			if after != "cache-d" {
				t.Fatal("removal moved key not owned by removed member")
			}
		}
		mod3, mod4 := 0, 0
		for _, b := range key {
			mod3 = (mod3*256 + int(b)) % 3
			mod4 = (mod4*256 + int(b)) % 4
		}
		if mod3 != mod4 {
			moduloMoved++
		}
	}
	if moved == 0 || moved == 10000 || len(counts) != 3 || len(fourCounts) != 4 || removed != moved {
		t.Fatal("degenerate distribution/remapping")
	}
	t.Logf("10000 seeded keys: three=%v four=%v ring added=%d removed=%d modulo moved each way=%d", counts, fourCounts, moved, removed, moduloMoved)
	if _, err := newRing([]member{members[0], members[0]}); err == nil {
		t.Fatal("accepted duplicate positions")
	}
}
