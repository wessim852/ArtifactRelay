package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"slices"
	"testing"
)

func TestConfigurationStrictStartup(t *testing.T) {
	data, err := os.ReadFile("../../config/gateway.json")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := loadConfiguration(bytes.NewReader(data)); err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct{ name, old, replacement string }{
		{"unknown", `"origin":`, `"typo":`},
		{"nested-unknown", `"id": "cache-a"`, `"id": "cache-a", "weight": 2`},
		{"case", `"origin":`, `"Origin":`},
		{"unicode-field-alias", `"schema_version":`, `"ſchema_version":`},
		{"duplicate", `"schema_version": 1,`, `"schema_version": 1, "schema_version": 1,`},
		{"schema", `"schema_version": 1`, `"schema_version": 2`},
		{"missing-schema", `"schema_version": 1,`, ``},
		{"algorithm", `"algorithm_version": 1`, `"algorithm_version": 0`},
		{"missing-algorithm", `"algorithm_version": 1,`, ``},
		{"membership", `"membership_version": 1`, `"membership_version": 0`},
		{"limit", `"requests": 32`, `"requests": 0`},
		{"unknown-limit", `"requests": 32`, `"requests_typo": 32`},
		{"raised-limit", `"requests": 32`, `"requests": 64`},
		{"fractional-limit", `"requests": 32`, `"requests": 1.5`},
		{"deadline", `"cache": 100`, `"cache": -1`},
		{"origin", `http://origin:8080`, `https://origin:8080`},
		{"duplicate-id", `"cache-b"`, `"cache-a"`},
		{"duplicate-endpoint", `redis-b:6379`, `redis-a:6379`},
		{"id", `"cache-a"`, `"Cache-a"`},
		{"host", `redis-a:6379`, `:6379`},
		{"no-port", `redis-a:6379`, `redis-a`},
		{"zero-port", `redis-a:6379`, `redis-a:0`},
		{"large-port", `redis-a:6379`, `redis-a:65536`},
		{"port", `redis-a:6379`, `redis-a:+6379`},
		{"null", `"membership_version": 1`, `"membership_version": null`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			bad := bytes.Replace(data, []byte(tc.old), []byte(tc.replacement), 1)
			if bytes.Equal(bad, data) {
				t.Fatal("test mutation did not apply")
			}
			if _, err := loadConfiguration(bytes.NewReader(bad)); err == nil {
				t.Fatal("accepted invalid configuration")
			}
		})
	}
	for _, bad := range [][]byte{append(append([]byte{}, data...), []byte(` {}`)...), []byte(`{`), []byte(`null`)} {
		if _, err := loadConfiguration(bytes.NewReader(bad)); err == nil {
			t.Fatal("accepted malformed/trailing JSON")
		}
	}
}

func TestConfigurationMembershipBounds(t *testing.T) {
	data, err := os.ReadFile("../../config/gateway.json")
	if err != nil {
		t.Fatal(err)
	}
	base, err := loadConfiguration(bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	for _, n := range []int{0, 1, 16, 17} {
		c := base
		c.Members = nil
		for i := 0; i < n; i++ {
			c.Members = append(c.Members, member{fmt.Sprintf("node_%d", i), fmt.Sprintf("node-%d:6379", i)})
		}
		encoded, err := json.Marshal(c)
		if err != nil {
			t.Fatal(err)
		}
		_, err = loadConfiguration(bytes.NewReader(encoded))
		if (err == nil) != (n >= 1 && n <= 16) {
			t.Fatalf("members=%d err=%v", n, err)
		}
	}
	for _, id := range []string{"", "abcdefghijklmnopqrstuvwxyz1234567", "has.dot", "has space", "é"} {
		base.Members[0].ID = id
		if err := base.validate(); err == nil {
			t.Errorf("accepted ID %q", id)
		}
	}
	base.Members[0] = member{"abcdefghijklmnopqrstuvwxyz123456", "[::1]:65535"}
	if err := base.validate(); err != nil {
		t.Fatal("rejected valid boundary ID/IPv6 endpoint", err)
	}
	if _, err := loadConfiguration(bytes.NewReader(bytes.Repeat([]byte(" "), 65537))); err == nil {
		t.Fatal("accepted oversized configuration")
	}
}

func TestConfigurationFingerprint(t *testing.T) {
	data, err := os.ReadFile("../../config/gateway.json")
	if err != nil {
		t.Fatal(err)
	}
	c, err := loadConfiguration(bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	original := c.fingerprint()
	if original != "55f27e019bbe4df4153f77dab2f3e4d38a99b181f93621641f8b29831e28a31a" {
		t.Fatalf("fingerprint differs from independent Python oracle: %s", original)
	}
	slices.Reverse(c.Members)
	if c.fingerprint() != original {
		t.Fatal("ordering changed fingerprint")
	}
	c.Members[0].Endpoint = "new:6379"
	if c.fingerprint() == original {
		t.Fatal("endpoint change did not change fingerprint")
	}
	original = c.fingerprint()
	c.MembershipVersion++
	if c.fingerprint() == original {
		t.Fatal("membership version did not change fingerprint")
	}
	original = c.fingerprint()
	c.AlgorithmVersion++
	if c.fingerprint() == original {
		t.Fatal("algorithm version did not change fingerprint")
	}
	original = c.fingerprint()
	c.SchemaVersion++
	if c.fingerprint() == original {
		t.Fatal("schema version did not change fingerprint")
	}
}
