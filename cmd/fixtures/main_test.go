package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func TestCorpusGenerationVerificationAndPreservation(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "corpus")
	if err := generate(dir); err != nil {
		t.Fatal(err)
	}
	before, err := os.ReadFile(filepath.Join(dir, "manifest.json"))
	if err != nil {
		t.Fatal(err)
	}
	var m manifest
	if err := json.Unmarshal(before, &m); err != nil {
		t.Fatal(err)
	}
	if len(m.Artifacts) != 262 || m.Artifacts[256].Digest != "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" {
		t.Fatal("wrong corpus shape or empty artifact digest")
	}
	if m.Artifacts[0].Digest != "9624a43eb5b992b3bead6805ba2733b7fc48312c4df5c577aff5f726300dd668" {
		t.Fatal("version-1 generation recipe changed")
	}
	if err := generate(dir); err == nil {
		t.Fatal("existing corpus was overwritten")
	}
	after, err := os.ReadFile(filepath.Join(dir, "manifest.json"))
	if err != nil || string(before) != string(after) {
		t.Fatal("refused generation changed existing manifest")
	}
	path := filepath.Join(dir, m.Artifacts[0].Digest)
	if err := os.Chmod(path, 0644); err != nil {
		t.Fatal(err)
	}
	file, err := os.OpenFile(path, os.O_WRONLY, 0)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := file.WriteAt([]byte{0, 1, 2, 3}, 0); err != nil {
		t.Fatal(err)
	}
	if err := file.Close(); err != nil {
		t.Fatal(err)
	}
	if err := verify(dir); err == nil {
		t.Fatal("corrupted artifact passed verification")
	}
}
