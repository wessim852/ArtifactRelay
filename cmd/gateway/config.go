package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"net"
	"sort"
	"strconv"
	"strings"
)

var errInvalidVersion = errors.New("require schema_version=1, algorithm_version=1 and positive membership_version")

type configuration struct {
	SchemaVersion     int            `json:"schema_version"`
	AlgorithmVersion  int            `json:"algorithm_version"`
	MembershipVersion int64          `json:"membership_version"`
	Origin            string         `json:"origin"`
	Limits            map[string]int `json:"limits"`
	Deadlines         map[string]int `json:"deadlines_ms"`
	Members           []member       `json:"members"`
}

func loadConfiguration(reader io.Reader) (configuration, error) {
	var c configuration
	data, err := io.ReadAll(io.LimitReader(reader, 65537))
	if err != nil {
		return c, err
	}
	if len(data) > 65536 {
		return c, fmt.Errorf("configuration exceeds 64 KiB")
	}
	// encoding/json otherwise accepts duplicate keys, nulls and case-insensitive field names.
	check := json.NewDecoder(bytes.NewReader(data))
	if err := checkJSON(check); err != nil {
		return c, err
	}
	if _, err := check.Token(); err != io.EOF {
		return c, fmt.Errorf("trailing configuration data")
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&c); err != nil {
		return c, err
	}
	if err := c.validate(); err != nil {
		return c, err
	}
	return c, nil
}

func checkJSON(d *json.Decoder) error {
	token, err := d.Token()
	if err != nil {
		return err
	}
	if token == nil {
		return fmt.Errorf("configuration values must not be null")
	}
	delim, ok := token.(json.Delim)
	if !ok {
		return nil
	}
	seen := map[string]bool{}
	for d.More() {
		if delim == '{' {
			token, err := d.Token()
			if err != nil {
				return err
			}
			key, ok := token.(string)
			if !ok || seen[key] || strings.Trim(key, "abcdefghijklmnopqrstuvwxyz0123456789_") != "" {
				return fmt.Errorf("duplicate or invalid configuration field %q", token)
			}
			seen[key] = true
		}
		if err := checkJSON(d); err != nil {
			return err
		}
	}
	_, err = d.Token()
	return err
}

func (c configuration) validate() error {
	if c.SchemaVersion != 1 || c.AlgorithmVersion != 1 || c.MembershipVersion <= 0 {
		return errInvalidVersion
	}
	// The approved MVP profile is fixed; configuration cannot silently raise resource caps.
	if !maps.Equal(c.Limits, map[string]int{"requests": 32, "origin_fetches": 4, "inbound_sockets": 64, "redis_sockets_per_node": 8}) ||
		!maps.Equal(c.Deadlines, map[string]int{"cache": 100, "origin": 2000, "request": 5000, "headers": 1000, "idle": 5000}) {
		return fmt.Errorf("limits and deadlines_ms must match the documented fixed profile")
	}
	if _, err := newGateway(c.Origin); err != nil {
		return err
	}
	if len(c.Members) < 1 || len(c.Members) > 16 {
		return fmt.Errorf("require 1–16 cache members")
	}
	ids, endpoints := map[string]bool{}, map[string]bool{}
	for _, m := range c.Members {
		if len(m.ID) < 1 || len(m.ID) > 32 || strings.Trim(m.ID, "abcdefghijklmnopqrstuvwxyz0123456789_-") != "" || ids[m.ID] {
			return fmt.Errorf("invalid or duplicate member ID %q", m.ID)
		}
		if err := validateEndpoint(m.Endpoint); err != nil {
			return err
		}
		if endpoints[m.Endpoint] {
			return fmt.Errorf("duplicate member endpoint %q", m.Endpoint)
		}
		ids[m.ID], endpoints[m.Endpoint] = true, true
	}
	return nil
}

func validateEndpoint(address string) error {
	host, port, err := net.SplitHostPort(address)
	n, portErr := strconv.Atoi(port)
	if err != nil || host == "" || strings.ContainsAny(host, " /?#@\\\t\r\n") || port == "" || strings.Trim(port, "0123456789") != "" || portErr != nil || n < 1 || n > 65535 {
		return fmt.Errorf("cache endpoint must have a nonempty host and numeric port 1–65535: %q", address)
	}
	return nil
}

func (c configuration) fingerprint() string {
	members := append([]member(nil), c.Members...)
	sort.Slice(members, func(i, j int) bool { return members[i].ID < members[j].ID })
	canonical, _ := json.Marshal(struct {
		Schema       int      `json:"schema_version"`
		Algorithm    int      `json:"algorithm_version"`
		Membership   int64    `json:"membership_version"`
		VirtualNodes int      `json:"virtual_nodes"`
		Members      []member `json:"members"`
	}{c.SchemaVersion, c.AlgorithmVersion, c.MembershipVersion, virtualNodes, members})
	sum := sha256.Sum256(canonical)
	return hex.EncodeToString(sum[:])
}
