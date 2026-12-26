package main

import (
	"artifactrelay/internal/telemetry"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/rand"
	"os"
	"path/filepath"
)

const (
	fixtureBudget = 320 << 20
	manifestLimit = 1 << 20
	fixtureSeed   = 1000
)

type artifact struct {
	Index  int    `json:"index"`
	Size   int64  `json:"size"`
	Digest string `json:"sha256"`
}

type manifest struct {
	Version   int        `json:"generator_version"`
	Seed      int64      `json:"seed"`
	Artifacts []artifact `json:"artifacts"`
}

func corpusSizes() []int64 {
	sizes := make([]int64, 256, 262)
	for i := range sizes {
		sizes[i] = 1 << 20
	}
	return append(sizes, 0, 1, 1024, 65536, 1048575, 1048576)
}

func generate(dir string) error {
	sizes := corpusSizes()
	var payload int64
	for _, size := range sizes {
		payload += size
	}
	// Reserve one artifact temporary and a full manifest allowance before writing.
	if payload+(1<<20)+manifestLimit > fixtureBudget {
		return errors.New("planned corpus exceeds fixture budget")
	}
	if err := os.Mkdir(dir, 0755); err != nil {
		return fmt.Errorf("create fresh corpus directory (existing data is preserved): %w", err)
	}
	m := manifest{Version: 1, Seed: fixtureSeed}
	for i, size := range sizes {
		file, err := os.CreateTemp(dir, ".artifact-")
		if err != nil {
			return err
		}
		hash := sha256.New()
		// Version 1 recipe: math/rand Source(seed+index), streamed in 32 KiB chunks.
		source := rand.New(rand.NewSource(fixtureSeed + int64(i)))
		_, copyErr := io.CopyBuffer(io.MultiWriter(file, hash), io.LimitReader(source, size), make([]byte, 32<<10))
		modeErr := file.Chmod(0444)
		closeErr := file.Close()
		if err := errors.Join(copyErr, modeErr, closeErr); err != nil {
			return err
		}
		digest := hex.EncodeToString(hash.Sum(nil))
		if err := os.Rename(file.Name(), filepath.Join(dir, digest)); err != nil {
			return err
		}
		m.Artifacts = append(m.Artifacts, artifact{Index: i, Size: size, Digest: digest})
	}
	data, err := json.MarshalIndent(m, "", "  ")
	if err != nil {
		return err
	}
	data = append(data, '\n')
	if len(data) > manifestLimit {
		return errors.New("manifest exceeds reserved allowance")
	}
	file, err := os.CreateTemp(dir, ".manifest-")
	if err != nil {
		return err
	}
	_, writeErr := file.Write(data)
	modeErr := file.Chmod(0444)
	closeErr := file.Close()
	if err := errors.Join(writeErr, modeErr, closeErr); err != nil {
		return err
	}
	if err := os.Rename(file.Name(), filepath.Join(dir, "manifest.json")); err != nil {
		return err
	}
	return verify(dir)
}

func verify(dir string) error {
	file, err := os.Open(filepath.Join(dir, "manifest.json"))
	if err != nil {
		return err
	}
	data, readErr := io.ReadAll(io.LimitReader(file, manifestLimit+1))
	closeErr := file.Close()
	if err := errors.Join(readErr, closeErr); err != nil {
		return err
	}
	if len(data) > manifestLimit {
		return errors.New("manifest exceeds allowance")
	}
	var m manifest
	if err := json.Unmarshal(data, &m); err != nil {
		return err
	}
	sizes := corpusSizes()
	if m.Version != 1 || m.Seed != fixtureSeed || len(m.Artifacts) != len(sizes) {
		return errors.New("manifest does not describe the approved version-1 corpus")
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		return err
	}
	if len(entries) != len(sizes)+1 {
		return errors.New("unexpected files or incomplete corpus")
	}
	var total int64
	for _, entry := range entries {
		info, err := entry.Info()
		if err != nil {
			return err
		}
		if !info.Mode().IsRegular() {
			return errors.New("fixture directory contains a non-regular file")
		}
		total += info.Size()
	}
	if total > fixtureBudget {
		return errors.New("fixture directory exceeds 320 MiB")
	}
	seen := make(map[string]bool, len(sizes))
	for i, item := range m.Artifacts {
		digest, err := hex.DecodeString(item.Digest)
		if err != nil || len(digest) != sha256.Size || hex.EncodeToString(digest) != item.Digest || seen[item.Digest] || item.Index != i || item.Size != sizes[i] {
			return fmt.Errorf("invalid manifest entry %d", i)
		}
		seen[item.Digest] = true
		file, err := os.Open(filepath.Join(dir, item.Digest))
		if err != nil {
			return err
		}
		hash := sha256.New()
		n, readErr := io.Copy(hash, io.LimitReader(file, item.Size+1))
		closeErr := file.Close()
		if err := errors.Join(readErr, closeErr); err != nil {
			return err
		}
		if n != item.Size || hex.EncodeToString(hash.Sum(nil)) != item.Digest {
			return fmt.Errorf("artifact %d size or digest mismatch", i)
		}
	}
	return nil
}

func main() {
	if len(os.Args) != 3 || (os.Args[1] != "generate" && os.Args[1] != "verify" && os.Args[1] != "serve") {
		fmt.Fprintln(os.Stderr, "usage: fixtures generate|verify|serve DIRECTORY")
		os.Exit(2)
	}
	var err error
	if os.Args[1] == "serve" {
		err = serve(os.Args[2])
	} else if os.Args[1] == "generate" {
		err = generate(os.Args[2])
	} else {
		err = verify(os.Args[2])
	}
	if err != nil {
		if os.Args[1] == "serve" {
			telemetry.Logger.Error("origin stopped")
		} else {
			fmt.Fprintln(os.Stderr, err)
		}
		os.Exit(1)
	}
	fmt.Println("verified approved 262-artifact synthetic corpus")
}
