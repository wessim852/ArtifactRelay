//go:build !campaign

package main

func observe(event, digest, owner string) {}

func observeState(*gateway) {}
