package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"testing"
	"time"
)

func TestSlotFilesRoundTrip(t *testing.T) {
	run := t.TempDir()
	job := formatJobLine("example/repo-a", kindCI, 7, 4242, "example-ci-ci-2-1700000000")
	if err := writeSlotFiles(run, kindCI, 2, "ENCODED", job); err != nil {
		t.Fatal(err)
	}
	for name, mode := range map[string]os.FileMode{jitFile: 0o400, jobFile: 0o600} {
		info, err := os.Stat(filepath.Join(run, kindCI, "2", name))
		if err != nil {
			t.Fatal(err)
		}
		if info.Mode().Perm() != mode {
			t.Errorf("%s mode %o, want %o", name, info.Mode().Perm(), mode)
		}
	}
	if info, _ := os.Stat(filepath.Join(run, kindCI, "2")); info.Mode().Perm() != 0o700 {
		t.Errorf("slot dir mode %o, want 700", info.Mode().Perm())
	}
	if got, _ := os.ReadFile(filepath.Join(run, kindCI, "2", jitFile)); string(got) != "ENCODED" {
		t.Errorf("jit = %q", got)
	}
	if got, _ := os.ReadFile(jobPath(run, kindCI, 2)); string(got) != "example/repo-a ci 7 4242 example-ci-ci-2-1700000000\n" {
		t.Errorf("job line = %q", got)
	}

	// A second write over a 0400 jit (a reused instance) replaces it.
	if err := writeSlotFiles(run, kindCI, 2, "SECOND", job); err != nil {
		t.Fatalf("rewrite over a read-only jit: %v", err)
	}

	recs := readJobFiles(run, []string{kindCI, kindQAE})
	if len(recs) != 1 {
		t.Fatalf("records = %+v", recs)
	}
	r := recs[0]
	if r.Err != nil || r.Kind != kindCI || r.Instance != 2 || r.Target != "example/repo-a" || r.SetID != 7 ||
		r.RunnerID != 4242 || r.RunnerName != "example-ci-ci-2-1700000000" || r.ModTime.IsZero() {
		t.Errorf("record = %+v", r)
	}

	if err := writeIdleStop(run, kindCI, 2); err != nil {
		t.Fatal(err)
	}
	if err := writeAssignment(run, kindCI, 2, []byte("{\"repository\":\"example/repo-a\",\"name\":\"Build\"}\n")); err != nil {
		t.Fatal(err)
	}
	if err := removeSlotFiles(run, kindCI, 2); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(run, kindCI, "2")); !os.IsNotExist(err) {
		t.Errorf("slot dir survived removal: %v", err)
	}
	if recs := readJobFiles(run, []string{kindCI}); len(recs) != 0 {
		t.Errorf("records after removal = %+v", recs)
	}
	if err := removeSlotFiles(run, kindCI, 2); err != nil {
		t.Errorf("removing an absent slot is not an error: %v", err)
	}
}

func TestReadJobFilesRebuildsTheRunDir(t *testing.T) {
	run := t.TempDir()
	write := func(rel, body string) {
		path := filepath.Join(run, rel)
		if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	write("qae/1/job", "example/repo-b qae 9 11 example-ci-qae-1-1700000001\n")
	write("ci/3/job", "example ci 1 12 example-ci-ci-3-1700000002\n")
	write("ci/1/job", "example ci 1 13 example-ci-ci-1-1700000003\n")
	write("ci/2/jit", "a jit with no job file is not a slot")
	write("ci/4/job", "not a job line\n")
	write("ci/5/job", "example qae 1 14 wrong-kind\n")
	write("ci/extra/job", "example ci 1 15 not-an-instance\n")
	write("other/1/job", "example other 1 16 not-a-configured-kind\n")

	recs := readJobFiles(run, []string{kindCI, kindQAE})
	var got []string
	for _, r := range recs {
		if r.Err != nil {
			got = append(got, r.Kind+"/"+strconv.Itoa(r.Instance)+" error")
			continue
		}
		got = append(got, r.Kind+"/"+strconv.Itoa(r.Instance)+" "+r.RunnerName)
	}
	want := []string{
		"ci/1 example-ci-ci-1-1700000003",
		"ci/3 example-ci-ci-3-1700000002",
		"ci/4 error",
		"ci/5 error",
		"qae/1 example-ci-qae-1-1700000001",
	}
	if strings.Join(got, "|") != strings.Join(want, "|") {
		t.Errorf("records\n got %v\nwant %v", got, want)
	}
	if recs := readJobFiles(filepath.Join(run, "absent"), []string{kindCI}); len(recs) != 0 {
		t.Errorf("an absent run dir yields %v", recs)
	}
}

func TestParseJobLine(t *testing.T) {
	for _, bad := range []string{"", "a b c d", "t ci 0 1 n", "t ci 1 0 n", "t ci x 1 n", "t ci 1 1 n extra"} {
		if _, _, _, _, _, err := parseJobLine(bad); err == nil {
			t.Errorf("parseJobLine(%q) accepted", bad)
		}
	}
}

func TestParseMemAvailable(t *testing.T) {
	got, err := parseMemAvailable(strings.NewReader("MemTotal:       24030000 kB\nMemFree:  100 kB\nMemAvailable:   20110000 kB\n"))
	if err != nil || got != 20110000*1024 {
		t.Errorf("got %d, %v", got, err)
	}
	if _, err := parseMemAvailable(strings.NewReader("MemTotal: 1 kB\n")); err == nil {
		t.Error("a meminfo without MemAvailable was accepted")
	}
}

func TestHostFilesReadTheRealFiles(t *testing.T) {
	dir := t.TempDir()
	meminfo := filepath.Join(dir, "meminfo")
	if err := os.WriteFile(meminfo, []byte("MemTotal: 8 kB\nMemAvailable:       2 kB\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	h := hostFiles{meminfo: meminfo}
	if got, err := h.MemAvailable(); err != nil || got != 2048 {
		t.Errorf("MemAvailable = %d, %v", got, err)
	}
	if !h.Exists(meminfo) || h.Exists(filepath.Join(dir, "absent")) {
		t.Error("Exists misreports")
	}
	if _, err := (hostFiles{meminfo: filepath.Join(dir, "absent")}).MemAvailable(); err == nil {
		t.Error("an absent meminfo read as a value")
	}
}

func TestJobTimingOmitsZeroTimesAndUnusableFields(t *testing.T) {
	rec := jobsRecord{Version: 1, Jobs: []jobTiming{{
		Kind: kindCI, Instance: 3, RunnerName: "box-ci-ci-3-1760000000",
		QueuedAt:  stamp(time.Date(2026, 10, 14, 18, 0, 0, 999_000_000, time.FixedZone("x", 3600))),
		StartedAt: stamp(time.Date(2026, 10, 14, 17, 1, 0, 0, time.UTC)), RunnerAssignedAt: stamp(time.Time{}),
	}}}
	data, err := json.Marshal(rec)
	if err != nil {
		t.Fatal(err)
	}
	want := `{"version":1,"jobs":[{"kind":"ci","instance":3,"runner_name":"box-ci-ci-3-1760000000",` +
		`"queued_at":"2026-10-14T17:00:00Z","started_at":"2026-10-14T17:01:00Z"}]}`
	if string(data) != want {
		t.Errorf("jobs.json = %s\nwant       %s", data, want)
	}
}

func TestReadJobHistory(t *testing.T) {
	entry := func(i int) jobTiming {
		return jobTiming{Kind: kindCI, Instance: 1, RunnerName: fmt.Sprintf("box-ci-ci-1-%d", i), Repository: "example/widgets",
			Name: "build", RunID: 123, JobID: "456", QueuedAt: "2026-10-14T17:59:00Z", StartedAt: "2026-10-14T18:00:00Z"}
	}
	write := func(t *testing.T, run string, data []byte) {
		t.Helper()
		if err := os.WriteFile(filepath.Join(run, jobsFile), data, 0o600); err != nil {
			t.Fatal(err)
		}
	}

	run := t.TempDir()
	if jobs, err := readJobHistory(run); jobs != nil || err != nil {
		t.Fatalf("absent file: %v, %v", jobs, err)
	}

	// A valid file loads, newest maxJobHistory kept.
	var many []jobTiming
	for i := 0; i < maxJobHistory+5; i++ {
		many = append(many, entry(i))
	}
	if err := writeLaneRecord(run, jobsFile, jobsRecord{Version: 1, Jobs: many}); err != nil {
		t.Fatal(err)
	}
	jobs, err := readJobHistory(run)
	if err != nil || len(jobs) != maxJobHistory || !reflect.DeepEqual(jobs[0], entry(5)) || jobs[len(jobs)-1] != many[len(many)-1] {
		t.Fatalf("valid file: %d jobs, %v", len(jobs), err)
	}

	for name, data := range map[string][]byte{
		"malformed":     []byte(`{"version":1,"jobs":[`),
		"trailing data": []byte(`{"version":1,"jobs":[]} x`),
		"wrong version": []byte(`{"version":2,"jobs":[]}`),
		"oversized":     append([]byte(`{"version":1,"jobs":[]}`), bytes.Repeat([]byte(" "), maxJobsFile)...),
	} {
		write(t, run, data)
		if jobs, err := readJobHistory(run); jobs != nil || err == nil {
			t.Errorf("%s: loaded %v, err %v", name, jobs, err)
		}
	}

	// A symlink is never followed, even to a valid record.
	target := filepath.Join(t.TempDir(), "elsewhere.json")
	if err := os.WriteFile(target, []byte(`{"version":1,"jobs":[{"kind":"ci","instance":1,"runner_name":"x","started_at":"2026-10-14T18:00:00Z"}]}`), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(filepath.Join(run, jobsFile)); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, filepath.Join(run, jobsFile)); err != nil {
		t.Fatal(err)
	}
	if jobs, err := readJobHistory(run); jobs != nil || err == nil {
		t.Errorf("symlink: loaded %v, err %v", jobs, err)
	}
}

func TestSlicePath(t *testing.T) {
	for lane, want := range map[string]string{
		"box-ci": "/cg/box.slice/box-ci.slice",
		"box":    "/cg/box.slice",
		"a-b-c":  "/cg/a.slice/a-b.slice/a-b-c.slice",
	} {
		if got := slicePath("/cg", lane); got != want {
			t.Errorf("slicePath(%q) = %q, want %q", lane, got, want)
		}
	}
}

func writeSlice(t *testing.T, root string, files map[string]string) {
	t.Helper()
	dir := slicePath(root, "box-ci")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	for name, body := range files {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
	}
}

const sliceStat = "anon 100\nfile 900\nactive_file 300\ninactive_file 200\nshmem 400\nfile_mapped 50\n"

func TestSliceMemoryReadsTheSlice(t *testing.T) {
	root := t.TempDir()
	writeSlice(t, root, map[string]string{"memory.high": "2000\n", "memory.max": "3000\n", "memory.current": "1000\n", "memory.stat": sliceStat})
	m, err := hostFiles{cgroupRoot: root}.SliceMemory("box-ci")
	// 1000 less the 500 of page cache, plus the 50 of it that is mapped
	if want := (SliceMemory{Name: "box-ci.slice", Limited: true, Limit: 2000, InUse: 550}); err != nil || m != want {
		t.Errorf("SliceMemory = %+v, %v; want %+v", m, err, want)
	}
	if m.Headroom() != 1450 {
		t.Errorf("Headroom = %d", m.Headroom())
	}
}

func TestSliceMemoryCountsMappedShmemOnce(t *testing.T) {
	root := t.TempDir()
	// 600 of shmem mapped from tmpfs: on the anon LRU, so in current and in file_mapped but not cache
	writeSlice(t, root, map[string]string{"memory.high": "2000\n", "memory.current": "1000\n",
		"memory.stat": "active_file 100\ninactive_file 100\nshmem 600\nfile_mapped 650\n"})
	m, err := hostFiles{cgroupRoot: root}.SliceMemory("box-ci")
	// 1000 less the 200 of cache, plus at most that 200 back: never more than current
	if err != nil || m.InUse != 1000 {
		t.Errorf("SliceMemory = %+v, %v; want InUse 1000", m, err)
	}
}

func TestSliceMemoryFallsBackToMemoryMax(t *testing.T) {
	root := t.TempDir()
	writeSlice(t, root, map[string]string{"memory.high": "max\n", "memory.max": "3000\n", "memory.current": "1000\n", "memory.stat": sliceStat})
	if m, err := (hostFiles{cgroupRoot: root}).SliceMemory("box-ci"); err != nil || !m.Limited || m.Limit != 3000 {
		t.Errorf("SliceMemory = %+v, %v", m, err)
	}
}

func TestSliceMemoryWithoutALimitOrACgroupChecksNothing(t *testing.T) {
	root := t.TempDir()
	if m, err := (hostFiles{cgroupRoot: root}).SliceMemory("box-ci"); err != nil || m.Limited {
		t.Errorf("no cgroup: SliceMemory = %+v, %v", m, err)
	}
	writeSlice(t, root, map[string]string{"memory.high": "max\n", "memory.max": "max\n"})
	if m, err := (hostFiles{cgroupRoot: root}).SliceMemory("box-ci"); err != nil || m.Limited {
		t.Errorf("no limit: SliceMemory = %+v, %v", m, err)
	}
}

func TestSliceMemoryRefusesAStatWithoutItsCounters(t *testing.T) {
	root := t.TempDir()
	writeSlice(t, root, map[string]string{"memory.high": "2000\n", "memory.max": "3000\n", "memory.current": "1000\n", "memory.stat": "anon 100\n"})
	if _, err := (hostFiles{cgroupRoot: root}).SliceMemory("box-ci"); err == nil || !strings.Contains(err.Error(), "active_file") {
		t.Errorf("err = %v", err)
	}
}
