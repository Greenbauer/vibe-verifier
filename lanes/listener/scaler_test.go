package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/actions/scaleset"
)

// startedLane is a harness whose org ci set has `assigned` jobs, reconciled once.
func startedLane(t *testing.T, cfg *Config, assigned int) (*harness, *fakeAPI) {
	t.Helper()
	h := newHarness(t, cfg)
	a := h.api(t, "example")
	h.lane.addSet(SetKey{"example", kindCI}, 41, a)
	h.lane.setAssigned(SetKey{"example", kindCI}, assigned)
	h.settle(t)
	return h, a
}

func TestLaneStartWritesTheRunDirThenStartsTheUnit(t *testing.T) {
	h, a := startedLane(t, orgConfig(), 2)
	started, _ := h.sys.calls()
	if !reflect.DeepEqual(started, []string{"example-ci-ci@1.service", "example-ci-ci@2.service"}) &&
		!reflect.DeepEqual(started, []string{"example-ci-ci@2.service", "example-ci-ci@1.service"}) {
		t.Fatalf("started %v", started)
	}
	for n := 1; n <= 2; n++ {
		name := fmt.Sprintf("box-ci-ci-%d-%d", n, t0.Unix())
		job, err := os.ReadFile(jobPath(h.run, kindCI, n))
		if err != nil {
			t.Fatal(err)
		}
		if !strings.HasPrefix(string(job), "example ci 41 ") || !strings.HasSuffix(string(job), " "+name+"\n") {
			t.Errorf("job file %d = %q", n, job)
		}
		jit, _ := os.ReadFile(filepath.Join(h.run, kindCI, fmt.Sprint(n), jitFile))
		if string(jit) != "JIT-FOR-"+name {
			t.Errorf("jit %d = %q", n, jit)
		}
	}
	for _, s := range a.snapshot().jits {
		if s.WorkFolder != "/home/runner/_work" || !strings.HasPrefix(s.Name, "box-ci-ci-") {
			t.Errorf("JIT setting %+v", s)
		}
	}
	for _, s := range h.lane.trackedSlots() {
		if s.Phase != PhaseIdle || s.RunnerID == 0 {
			t.Errorf("slot %+v", s)
		}
	}
	if strings.Contains(h.log.all(), "JIT-FOR-") {
		t.Error("the JIT config reached the log")
	}
}

func TestLaneFailedStartRemovesTheRunnerAndItsFiles(t *testing.T) {
	cfg := orgConfig()
	h := newHarness(t, cfg)
	h.sys.startErr["example-ci-ci@1.service"] = errBoom
	a := h.api(t, "example")
	h.lane.addSet(SetKey{"example", kindCI}, 41, a)
	h.lane.setAssigned(SetKey{"example", kindCI}, 1)
	h.settle(t)
	snap := a.snapshot()
	if len(snap.removed) != 1 || snap.removed[0] != 1001 {
		t.Fatalf("removed runners %v, want the minted 1001", snap.removed)
	}
	if _, err := os.Stat(slotDir(h.run, kindCI, 1)); !os.IsNotExist(err) {
		t.Errorf("slot files survived a failed start: %v", err)
	}
	if got := h.lane.trackedSlots(); len(got) != 0 {
		t.Errorf("a failed start is still tracked: %+v", got)
	}
	// The next round tries again.
	delete(h.sys.startErr, "example-ci-ci@1.service")
	h.settle(t)
	if got := h.lane.trackedSlots(); len(got) != 1 || got[0].Phase != PhaseIdle {
		t.Errorf("retry: %+v", got)
	}
}

func TestLaneFailedMintLeavesNothingBehind(t *testing.T) {
	h := newHarness(t, orgConfig())
	a := h.api(t, "example")
	a.jitErr = errBoom
	h.lane.addSet(SetKey{"example", kindCI}, 41, a)
	h.lane.setAssigned(SetKey{"example", kindCI}, 1)
	h.settle(t)
	if started, _ := h.sys.calls(); len(started) != 0 || len(h.lane.trackedSlots()) != 0 {
		t.Errorf("started %v, tracked %v", started, h.lane.trackedSlots())
	}
	if _, err := os.Stat(slotDir(h.run, kindCI, 1)); !os.IsNotExist(err) {
		t.Errorf("files written without a runner: %v", err)
	}
}

func TestLaneFollowsAJobToItsEnd(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	s := h.lane.trackedSlots()[0]
	h.lane.jobStarted(SetKey{"example", kindCI}, &scaleset.JobStarted{RunnerName: s.RunnerName})
	if got := h.lane.trackedSlots()[0].Phase; got != PhaseBusy {
		t.Fatalf("after JobStarted: %s", got)
	}
	h.lane.jobCompleted(SetKey{"example", kindCI}, &scaleset.JobCompleted{RunnerName: s.RunnerName, Result: "succeeded"})
	h.lane.setAssigned(SetKey{"example", kindCI}, 0)
	h.settle(t)
	if got := h.lane.trackedSlots(); len(got) != 1 || got[0].Phase != PhaseDone {
		t.Fatalf("a completed slot whose unit still runs its cleanup: %+v", got)
	}
	// The slot's cleanup removes the job file last, then the unit is inactive.
	if err := removeSlotFiles(h.run, kindCI, 1); err != nil {
		t.Fatal(err)
	}
	h.sys.set("example-ci-ci@1.service", "inactive")
	h.settle(t)
	if got := h.lane.trackedSlots(); len(got) != 0 {
		t.Errorf("a finished slot is still tracked: %+v", got)
	}
	if started, stopped := h.sys.calls(); len(started) != 1 || len(stopped) != 0 {
		t.Errorf("started %v, stopped %v: the listener never stops a slot that ran a job", started, stopped)
	}
}

func TestJobAssignmentIsWrittenKeptAndRemovedWithTheSlot(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	s := h.lane.trackedSlots()[0]
	h.lane.jobStarted(SetKey{"example", kindCI}, &scaleset.JobStarted{
		RunnerName: s.RunnerName,
		JobMessageBase: scaleset.JobMessageBase{
			OwnerName: "example", RepositoryName: "widgets",
			JobDisplayName: "Build", WorkflowRunID: 42, JobID: "7",
		},
	})
	path := filepath.Join(slotDir(h.run, kindCI, s.Instance), assignmentFile)
	body, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	want := "{\"repository\":\"example/widgets\",\"name\":\"Build\",\"run_id\":42,\"job_id\":\"7\"}\n"
	if string(body) != want {
		t.Fatalf("assignment = %s", body)
	}
	info, err := os.Stat(path)
	if err != nil || info.Mode().Perm() != 0o600 {
		t.Fatalf("assignment mode %v", info.Mode().Perm())
	}
	job, err := os.ReadFile(jobPath(h.run, kindCI, s.Instance))
	if err != nil || len(strings.Fields(string(job))) != 5 {
		t.Fatalf("job line = %q", job)
	}

	// A restart adopts the running slot and leaves the record where the sampler reads it.
	restarted := newLane(h.lane.cfg, h.run, h.sys, h.host, h.lane.newAPI, h.log.logf)
	restarted.now = h.lane.now
	restarted.rebuild()
	if got, err := os.ReadFile(path); err != nil || string(got) != want {
		t.Fatalf("assignment after adoption = %q, %v", got, err)
	}
	if got := restarted.trackedSlots(); len(got) != 1 || got[0].RunnerName != s.RunnerName {
		t.Fatalf("adopted %+v", got)
	}

	// The slot script removes jit and job, then rmdir, which cannot remove this file. Once the
	// unit is inactive the listener removes it and the directory.
	if err := os.Remove(filepath.Join(slotDir(h.run, kindCI, s.Instance), jitFile)); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(jobPath(h.run, kindCI, s.Instance)); err != nil {
		t.Fatal(err)
	}
	h.sys.set(unitName(h.lane.cfg.Name, kindCI, s.Instance), "inactive")
	restarted.reconcile()
	if !restarted.waitInflight(5 * time.Second) {
		t.Fatal("runner removal did not finish")
	}
	if _, err := os.Stat(slotDir(h.run, kindCI, s.Instance)); !os.IsNotExist(err) {
		t.Fatalf("slot dir left behind: %v", err)
	}

	// The slot script can remove the job file while the listener is down, leaving the record
	// behind. A restart with nothing to adopt still removes it.
	leftover := slotDir(h.run, kindCI, s.Instance)
	if err := os.MkdirAll(leftover, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(leftover, assignmentFile), []byte(want), 0o600); err != nil {
		t.Fatal(err)
	}
	restarted.rebuild()
	if _, err := os.Stat(leftover); !os.IsNotExist(err) {
		t.Fatalf("a leftover job record survived a restart: %v", err)
	}
}

func TestLaneIdleStopRemovesTheRunnerBeforeStoppingTheUnit(t *testing.T) {
	cfg := userConfig()
	h := newHarness(t, cfg)
	key := SetKey{"example/repo-a", kindCI}
	a := h.api(t, key.Target)
	h.lane.addSet(key, 8, a)
	h.lane.setAssigned(key, 1)
	h.settle(t)
	runner := h.lane.trackedSlots()[0].RunnerID

	var markerAtStop bool
	var removedAtStop []int64
	h.sys.onStop = func(string) {
		_, err := os.Stat(filepath.Join(slotDir(h.run, kindCI, 1), idleStopFile))
		markerAtStop = err == nil
		removedAtStop = a.snapshot().removed
	}
	h.lane.setAssigned(key, 0) // the job was cancelled before the runner took it
	h.advance(4 * time.Minute)
	h.settle(t)
	if _, stopped := h.sys.calls(); len(stopped) != 0 {
		t.Fatalf("stopped %v before idle_stop_sec", stopped)
	}
	h.advance(2 * time.Minute)
	h.settle(t)
	if _, stopped := h.sys.calls(); !reflect.DeepEqual(stopped, []string{"example-ci-ci@1.service"}) {
		t.Fatalf("stopped %v", stopped)
	}
	if !markerAtStop || !reflect.DeepEqual(removedAtStop, []int64{runner}) {
		t.Errorf("at stop: marker %v, removed %v; want the marker and runner %d removed first", markerAtStop, removedAtStop, runner)
	}
	// The unit is gone; the slot's cleanup would remove the files. Here they are left, so the
	// next round finds a job file with no running unit and clears it.
	h.settle(t)
	if len(h.lane.trackedSlots()) != 0 {
		t.Errorf("tracked after the stop: %+v", h.lane.trackedSlots())
	}
	if _, err := os.Stat(slotDir(h.run, kindCI, 1)); !os.IsNotExist(err) {
		t.Errorf("leftover files not cleared: %v", err)
	}
}

func TestLaneIdleStopLeavesARunnerThatJustTookAJob(t *testing.T) {
	h := newHarness(t, userConfig())
	key := SetKey{"example/repo-a", kindCI}
	a := h.api(t, key.Target)
	h.lane.addSet(key, 8, a)
	h.lane.setAssigned(key, 1)
	h.settle(t)
	a.mu.Lock()
	a.removeErr = fmt.Errorf("request failed: %w", scaleset.JobStillRunningError)
	a.mu.Unlock()
	h.lane.setAssigned(key, 0)
	h.advance(10 * time.Minute)
	h.settle(t)
	if _, stopped := h.sys.calls(); len(stopped) != 0 {
		t.Fatalf("a runner GitHub would not remove was stopped: %v", stopped)
	}
	if _, err := os.Stat(filepath.Join(slotDir(h.run, kindCI, 1), idleStopFile)); !os.IsNotExist(err) {
		t.Errorf("the idle-stop marker was left behind: %v", err)
	}
	s := h.lane.trackedSlots()[0]
	if s.Phase != PhaseIdle || !s.Since.Equal(h.now) {
		t.Errorf("slot %+v, want idle and aged afresh", s)
	}
	h.settle(t) // aged afresh: no second attempt straight away
	if n := len(a.snapshot().removed); n != 1 {
		t.Errorf("%d removal attempts, want 1", n)
	}
}

func TestLaneRebuildAdoptsRunningSlotsAndClearsLeftovers(t *testing.T) {
	h := newHarness(t, userConfig())
	if err := writeSlotFiles(h.run, kindCI, 1, "J1", formatJobLine("example/repo-a", kindCI, 8, 501, "box-ci-ci-1-1")); err != nil {
		t.Fatal(err)
	}
	if err := writeSlotFiles(h.run, kindCI, 2, "J2", formatJobLine("example/repo-b", kindCI, 9, 502, "box-ci-ci-2-1")); err != nil {
		t.Fatal(err)
	}
	h.sys.set("example-ci-ci@1.service", "active")
	h.lane.rebuild()
	if !h.lane.waitInflight(5 * time.Second) {
		t.Fatal("rebuild removals did not finish")
	}
	got := h.lane.trackedSlots()
	if len(got) != 1 || got[0].Instance != 1 || got[0].RunnerID != 501 || got[0].Set != (SetKey{"example/repo-a", kindCI}) {
		t.Fatalf("adopted %+v", got)
	}
	if _, err := os.Stat(slotDir(h.run, kindCI, 2)); !os.IsNotExist(err) {
		t.Errorf("a leftover job file of an inactive unit survived: %v", err)
	}
	if removed := h.api(t, "example/repo-b").snapshot().removed; !reflect.DeepEqual(removed, []int64{502}) {
		t.Errorf("leftover runner removals %v", removed)
	}
	// The adopted slot counts against its set: one assigned job starts nothing more.
	key := SetKey{"example/repo-a", kindCI}
	h.lane.addSet(key, 8, h.api(t, key.Target))
	h.lane.setAssigned(key, 1)
	h.settle(t)
	if started, _ := h.sys.calls(); len(started) != 0 {
		t.Errorf("started %v next to an adopted slot", started)
	}
}

func TestLaneCountsAUnitItDidNotStart(t *testing.T) {
	cfg := orgConfig()
	cfg.Budget.Slots = 1
	h := newHarness(t, cfg)
	h.sys.set("example-ci-ci@1.service", "active")
	a := h.api(t, "example")
	h.lane.addSet(SetKey{"example", kindCI}, 41, a)
	h.lane.setAssigned(SetKey{"example", kindCI}, 1)
	h.settle(t)
	if started, _ := h.sys.calls(); len(started) != 0 {
		t.Errorf("started %v while the only instance runs something else", started)
	}
	if !h.log.has("without a slot this listener started") || !h.log.has("budget") {
		t.Errorf("log:\n%s", h.log.all())
	}
}

func TestLaneAdmissionRefusalIsLoggedWithMemAvailable(t *testing.T) {
	h := newHarness(t, orgConfig())
	h.host.mem = 3 * gib
	a := h.api(t, "example")
	h.lane.addSet(SetKey{"example", kindCI}, 41, a)
	h.lane.setAssigned(SetKey{"example", kindCI}, 2)
	h.settle(t)
	h.settle(t) // a repeat within a minute is not logged again
	if started, _ := h.sys.calls(); len(started) != 0 {
		t.Fatalf("started %v", started)
	}
	if n := strings.Count(h.log.all(), "admission"); n != 1 || !h.log.has("MemAvailable 3221225472 bytes") {
		t.Errorf("admission logged %d times:\n%s", n, h.log.all())
	}
}

func TestLaneSliceMemoryRefusalIsLogged(t *testing.T) {
	h := newHarness(t, orgConfig())
	h.host.slice = SliceMemory{Limited: true, Limit: 22 * gib, InUse: 20 * gib}
	a := h.api(t, "example")
	h.lane.addSet(SetKey{"example", kindCI}, 41, a)
	h.lane.setAssigned(SetKey{"example", kindCI}, 2)
	h.settle(t)
	if started, _ := h.sys.calls(); len(started) != 0 {
		t.Fatalf("started %v", started)
	}
	if !h.log.has("slice_memory") || !h.log.has("of its 23622320128 limit") {
		t.Errorf("log:\n%s", h.log.all())
	}
	h.host.mu.Lock()
	h.host.slice.InUse = 10 * gib // a job finished: the next round starts both
	h.host.mu.Unlock()
	h.settle(t)
	if started, _ := h.sys.calls(); len(started) != 2 {
		t.Errorf("after the slice freed up, started %v", started)
	}
}

func TestLaneUnreadableSliceRefusesEveryStart(t *testing.T) {
	h := newHarness(t, orgConfig())
	h.host.sliceErr = errors.New("permission denied")
	a := h.api(t, "example")
	h.lane.addSet(SetKey{"example", kindCI}, 41, a)
	h.lane.setAssigned(SetKey{"example", kindCI}, 1)
	h.settle(t)
	if started, _ := h.sys.calls(); len(started) != 0 {
		t.Fatalf("started %v", started)
	}
	if !h.log.has("memory unreadable (permission denied)") {
		t.Errorf("log:\n%s", h.log.all())
	}
}

func TestLaneQAEWaitsForItsRequiredFile(t *testing.T) {
	h := newHarness(t, orgConfig())
	h.host.files["/var/lib/example-ci/store/auth.json"] = false
	a := h.api(t, "example")
	key := SetKey{"example", kindQAE}
	h.lane.addSet(key, 42, a)
	h.lane.setAssigned(key, 1)
	h.settle(t)
	if started, _ := h.sys.calls(); len(started) != 0 || !h.log.has("store/auth.json missing for every free instance") {
		t.Fatalf("started %v; log:\n%s", started, h.log.all())
	}
	h.host.files["/var/lib/example-ci/store/auth.json"] = true
	h.settle(t)
	if started, _ := h.sys.calls(); !reflect.DeepEqual(started, []string{"example-ci-qae@1.service"}) {
		t.Errorf("started %v", started)
	}
}

// TestLaneWaitKindHasItsOwnBudget: with the shared budget held (here by a unit the listener did not
// start), waiters still start on their own instances, and the heartbeat reports both budgets.
func TestLaneWaitKindHasItsOwnBudget(t *testing.T) {
	cfg := waitConfig()
	cfg.Budget.Slots = 1
	cfg.Kinds[kindWait] = KindConfig{SetName: "example-wait", Labels: []string{"self-hosted", "example-wait"}, Slots: 2, ContainerMemoryBytes: gib}
	h := newHarness(t, cfg)
	h.sys.set("example-ci-ci@1.service", "active")
	a := h.api(t, "example")
	h.lane.addSet(SetKey{"example", kindCI}, 41, a)
	h.lane.addSet(SetKey{"example", kindWait}, 43, a)
	h.lane.setAssigned(SetKey{"example", kindCI}, 1)
	h.lane.setAssigned(SetKey{"example", kindWait}, 3)
	h.settle(t)
	started, _ := h.sys.calls()
	if want := []string{"example-ci-wait@1.service", "example-ci-wait@2.service"}; !reflect.DeepEqual(sorted(started), want) {
		t.Fatalf("started %v, want %v; log:\n%s", started, want, h.log.all())
	}
	if !h.log.has("no start for example ci: budget: 1 of 1 slots in use") {
		t.Errorf("log:\n%s", h.log.all())
	}
	if got := h.lane.heartbeat(); got != "heartbeat: 2 scale sets served, 1 of 1 slots in use, 2 of 2 wait slots" {
		t.Errorf("heartbeat %q", got)
	}
}

// TestLaneWaitSlotsStartWhileAQAEStoreIsMissing: the wait kind's own budget and qae's per-instance
// Codex stores compose. With qae's only store not logged in, a qae job is refused while the waiters
// start on their own instances, and the qae job starts once the store is seeded.
func TestLaneWaitSlotsStartWhileAQAEStoreIsMissing(t *testing.T) {
	cfg := waitConfig()
	store := "/var/lib/example-ci/store/auth.json"
	h := newHarness(t, cfg)
	h.host.files[store] = false
	a := h.api(t, "example")
	qae, wait := SetKey{"example", kindQAE}, SetKey{"example", kindWait}
	h.lane.addSet(qae, 42, a)
	h.lane.addSet(wait, 43, a)
	h.lane.setAssigned(qae, 1)
	h.lane.setAssigned(wait, 2)
	h.settle(t)
	started, _ := h.sys.calls()
	if want := []string{"example-ci-wait@1.service", "example-ci-wait@2.service"}; !reflect.DeepEqual(sorted(started), want) || !h.log.has(store+" missing for every free instance") {
		t.Fatalf("started %v, want %v; log:\n%s", started, want, h.log.all())
	}
	h.host.files[store] = true
	h.settle(t)
	if started, _ := h.sys.calls(); !reflect.DeepEqual(sorted(started), []string{"example-ci-qae@1.service", "example-ci-wait@1.service", "example-ci-wait@2.service"}) {
		t.Errorf("started %v", started)
	}
}

// TestLaneQAEInstanceWaitsForItsOwnStore: with qae_concurrency 2 each qae instance has its own Codex
// login store. Instance 1's store is not logged in yet, so a job starts on instance 2, whose store is,
// and a second job waits rather than taking instance 1; once store 1 holds a login it starts there.
func TestLaneQAEInstanceWaitsForItsOwnStore(t *testing.T) {
	cfg := orgConfig()
	cfg.Budget.Slots, cfg.Budget.QAEConcurrency = 4, 2
	store1, store2 := "/var/lib/example-ci/codex/auth.json", "/var/lib/example-ci/codex-2/auth.json"
	cfg.Kinds[kindQAE] = KindConfig{SetName: "example-qae", Labels: []string{"example-qae"}, RequiresFiles: []string{store1, store2}}
	if err := cfg.validate(); err != nil {
		t.Fatalf("qae_concurrency 2 with a store per instance is refused: %v", err)
	}
	h := newHarness(t, cfg)
	h.host.files[store1], h.host.files[store2] = false, true
	a := h.api(t, "example")
	key := SetKey{"example", kindQAE}
	h.lane.addSet(key, 42, a)
	h.lane.setAssigned(key, 2)
	h.settle(t)
	if started, _ := h.sys.calls(); !reflect.DeepEqual(started, []string{"example-ci-qae@2.service"}) || !h.log.has(store1+" missing for every free instance") {
		t.Fatalf("started %v; log:\n%s", started, h.log.all())
	}
	h.host.files[store1] = true
	h.settle(t)
	if started, _ := h.sys.calls(); !reflect.DeepEqual(started, []string{"example-ci-qae@2.service", "example-ci-qae@1.service"}) {
		t.Errorf("started %v", started)
	}
}

// TestSupervisedSetStartsASlotThroughTheListenerPackage runs the real listener package over a
// fake session: the session's initial statistics (one assigned job) reach the lane and start one
// slot; a failed long poll closes the session and a new one is opened; cancelling closes it.
func TestSupervisedSetStartsASlotThroughTheListenerPackage(t *testing.T) {
	cfg := orgConfig()
	h := newHarness(t, cfg)
	a := h.api(t, "example")
	first := true
	a.newSession = func() *fakeSession {
		s := &fakeSession{assigned: 1}
		if first {
			s.getErr, first = errBoom, false
		}
		return s
	}
	m := newSetManager(cfg, h.lane, "box", h.log.logf, func(error) {})
	m.reopenDelay = time.Millisecond
	key := SetKey{"example", kindCI}
	h.lane.addSet(key, 41, a)
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() {
		m.superviseSet(ctx, key, a, 41)
		close(done)
	}()
	deadline := time.Now().Add(5 * time.Second)
	for {
		a.mu.Lock()
		opened := len(a.sessions)
		a.mu.Unlock()
		started, _ := h.sys.calls()
		if opened == 2 && len(started) == 1 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("sessions %d, started %v; log:\n%s", opened, started, h.log.all())
		}
		time.Sleep(5 * time.Millisecond)
	}
	cancel()
	<-done
	h.lane.waitInflight(5 * time.Second)
	a.mu.Lock()
	defer a.mu.Unlock()
	if !a.sessions[0].isClosed() || !a.sessions[1].isClosed() {
		t.Errorf("sessions closed: %v %v", a.sessions[0].isClosed(), a.sessions[1].isClosed())
	}
	if started, _ := h.sys.calls(); len(started) != 1 {
		t.Errorf("started %v, want one slot for one assigned job across both sessions", started)
	}
}

// TestLaneStopInFlightKeepsItsInstance: while an idle stop is in flight its instance stays
// reserved, even if the unit went inactive and its files are gone, so the stop cannot land on a
// slot started on the same instance.
func TestLaneStopInFlightKeepsItsInstance(t *testing.T) {
	cfg := userConfig()
	cfg.Budget.Slots = 1
	h := newHarness(t, cfg)
	keyA, keyB := SetKey{"example/repo-a", kindCI}, SetKey{"example/repo-b", kindCI}
	a := h.api(t, keyA.Target)
	h.lane.addSet(keyA, 8, a)
	h.lane.setAssigned(keyA, 1)
	h.settle(t)
	h.lane.setAssigned(keyA, 0)
	h.advance(10 * time.Minute)
	gate := make(chan struct{})
	a.mu.Lock()
	a.removeGate = gate
	a.mu.Unlock()
	h.lane.reconcile() // the idle stop begins: marker written, then it waits on GitHub
	marker := filepath.Join(slotDir(h.run, kindCI, 1), idleStopFile)
	waitFor(t, func() bool { _, err := os.Stat(marker); return err == nil }, "the idle-stop marker")

	// Meanwhile the runner exits, the slot's cleanup runs, and another set has a job.
	if err := removeSlotFiles(h.run, kindCI, 1); err != nil {
		t.Fatal(err)
	}
	h.sys.set("example-ci-ci@1.service", "inactive")
	h.lane.addSet(keyB, 9, h.api(t, keyB.Target))
	h.lane.setAssigned(keyB, 1)
	h.lane.reconcile()
	// A start reserves its instance synchronously, so the tracked slots show it at once.
	if s := h.lane.trackedSlots(); len(s) != 1 || s[0].Set != keyA || s[0].Phase != PhaseStopping {
		t.Fatalf("while the stop is in flight the lane tracks %+v; log:\n%s", s, h.log.all())
	}
	close(gate)
	if !h.lane.waitInflight(5 * time.Second) {
		t.Fatal("the stop did not finish")
	}
	h.settle(t) // now the instance frees, and repo-b's job gets it
	started, stopped := h.sys.calls()
	if len(started) != 2 || !reflect.DeepEqual(stopped, []string{"example-ci-ci@1.service"}) {
		t.Errorf("started %v, stopped %v", started, stopped)
	}
	if s := h.lane.trackedSlots(); len(s) != 1 || s[0].Set != keyB {
		t.Errorf("tracked %+v", s)
	}
}

func TestLaneRemovesTheRunnerOfASlotThatExitedWithoutAJob(t *testing.T) {
	h, a := startedLane(t, orgConfig(), 1)
	runner := h.lane.trackedSlots()[0].RunnerID
	if err := removeSlotFiles(h.run, kindCI, 1); err != nil { // the unit ended (RuntimeMaxSec) and cleaned up
		t.Fatal(err)
	}
	h.sys.set("example-ci-ci@1.service", "inactive")
	h.lane.setAssigned(SetKey{"example", kindCI}, 0)
	h.settle(t)
	if removed := a.snapshot().removed; !reflect.DeepEqual(removed, []int64{runner}) {
		t.Errorf("removed %v, want the idle slot's runner %d", removed, runner)
	}
}

func TestLaneIdleStopsASlotWhoseSetIsNoLongerServed(t *testing.T) {
	h := newHarness(t, userConfig())
	key := SetKey{"example/repo-a", kindCI}
	h.lane.addSet(key, 8, h.api(t, key.Target))
	h.lane.setAssigned(key, 1)
	h.settle(t)
	h.lane.removeSet(key) // the repository was dropped
	h.advance(10 * time.Minute)
	h.settle(t)
	if _, stopped := h.sys.calls(); !reflect.DeepEqual(stopped, []string{"example-ci-ci@1.service"}) {
		t.Errorf("stopped %v, want the dropped set's idle slot", stopped)
	}
}

// warmLane is an org lane with a warm pool of two, both started at t0 (their units' start time).
func warmLane(t *testing.T) (*harness, *fakeAPI) {
	t.Helper()
	cfg := orgConfig()
	cfg.Budget.MinRunners = 2
	h, a := startedLane(t, cfg, 0)
	if got := h.lane.trackedSlots(); len(got) != 2 {
		t.Fatalf("warm pool %+v", got)
	}
	return h, a
}

// TestLaneRecyclesWarmSlotsOneAtATime: a warm slot whose unit has been up past warm_max_age_sec
// is recycled the way an idle stop stops a slot (marker, runner removed, then the unit stopped), a
// fresh one starts in its place, and the other old slot goes only once the fresh one is up.
func TestLaneRecyclesWarmSlotsOneAtATime(t *testing.T) {
	h, a := warmLane(t)
	h.advance(19 * time.Minute)
	h.settle(t)
	if _, stopped := h.sys.calls(); len(stopped) != 0 {
		t.Fatalf("recycled %v before warm_max_age_sec", stopped)
	}
	first := h.lane.trackedSlots()[0]
	var markerAtStop bool
	var removedAtStop []int64
	h.sys.onStop = func(unit string) {
		if unit == "example-ci-ci@1.service" {
			_, err := os.Stat(filepath.Join(slotDir(h.run, kindCI, 1), idleStopFile))
			markerAtStop, removedAtStop = err == nil, a.snapshot().removed
		}
	}
	h.advance(2 * time.Minute)
	h.settle(t)
	if _, stopped := h.sys.calls(); !reflect.DeepEqual(stopped, []string{"example-ci-ci@1.service"}) {
		t.Fatalf("stopped %v, want one warm slot per plan", stopped)
	}
	if !markerAtStop || !reflect.DeepEqual(removedAtStop, []int64{first.RunnerID}) {
		t.Errorf("at stop: marker %v, removed %v; want the marker and runner %d removed first", markerAtStop, removedAtStop, first.RunnerID)
	}
	if !h.log.has("example-ci-ci@1.service has been up 21m0s without a job") || !h.log.has("warm-recycled example-ci-ci@1.service") {
		t.Errorf("log:\n%s", h.log.all())
	}
	h.settle(t) // the recycled slot is gone: a fresh one starts, and the other old one waits for it
	if started, stopped := h.sys.calls(); len(started) != 3 || len(stopped) != 1 {
		t.Fatalf("started %v, stopped %v", started, stopped)
	}
	h.settle(t) // the fresh one is up: now the other old one goes
	if _, stopped := h.sys.calls(); !reflect.DeepEqual(stopped, []string{"example-ci-ci@1.service", "example-ci-ci@2.service"}) {
		t.Fatalf("stopped %v", stopped)
	}
	h.settle(t)
	slots := h.lane.trackedSlots()
	if started, _ := h.sys.calls(); len(started) != 4 || len(slots) != 2 {
		t.Fatalf("started %v, tracked %+v", started, slots)
	}
	for _, s := range slots {
		if s.Phase != PhaseIdle || s.RunnerID == first.RunnerID {
			t.Errorf("after both recycles: %+v", s)
		}
	}
}

// TestLaneWarmRecycleLeavesARunnerThatJustTookAJob: GitHub refusing the removal (422) leaves the
// slot running with its marker gone; once its job is reported it is busy and never tried again.
func TestLaneWarmRecycleLeavesARunnerThatJustTookAJob(t *testing.T) {
	h, a := warmLane(t)
	a.mu.Lock()
	a.removeErr = fmt.Errorf("request failed: %w", scaleset.JobStillRunningError)
	a.mu.Unlock()
	first := h.lane.trackedSlots()[0]
	h.advance(21 * time.Minute)
	h.settle(t)
	if _, stopped := h.sys.calls(); len(stopped) != 0 {
		t.Fatalf("a runner GitHub would not remove was stopped: %v", stopped)
	}
	if _, err := os.Stat(filepath.Join(slotDir(h.run, kindCI, 1), idleStopFile)); !os.IsNotExist(err) {
		t.Errorf("the idle-stop marker was left behind: %v", err)
	}
	if s := h.lane.trackedSlots()[0]; s.Phase != PhaseIdle || s.RunnerID != first.RunnerID {
		t.Errorf("slot %+v, want it left idle", s)
	}
	key := SetKey{"example", kindCI}
	h.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: first.RunnerName})
	h.lane.setAssigned(key, 1)
	h.settle(t)
	h.settle(t)
	attempts := 0
	for _, id := range a.snapshot().removed {
		if id == first.RunnerID {
			attempts++
		}
	}
	if attempts != 1 {
		t.Errorf("%d removals of the runner that took a job, want the one refused", attempts)
	}
}

// TestLaneWarmRecycleWaitsIdleStopSecAfterARefusal: a slot whose recycle GitHub refused (422) is
// not tried again until idle_stop_sec after the refusal, however often the lane plans in between,
// although its unit stays past warm_max_age_sec the whole time.
func TestLaneWarmRecycleWaitsIdleStopSecAfterARefusal(t *testing.T) {
	idleStop := time.Duration(orgConfig().IdleStopSec) * time.Second
	cases := []struct {
		name  string
		after time.Duration // from the refusal to the next plan
		tries int           // removals of the slot's runner asked for, the refused one included
	}{
		{"not at the next plan, 5 s later", 5 * time.Second, 1},
		{"not a second before idle_stop_sec", idleStop - time.Second, 1},
		{"again at idle_stop_sec", idleStop, 2},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			cfg := orgConfig()
			cfg.Budget.MinRunners = 1
			h, a := startedLane(t, cfg, 0)
			a.mu.Lock()
			a.removeErr = fmt.Errorf("request failed: %w", scaleset.JobStillRunningError)
			a.mu.Unlock()
			warm := h.lane.trackedSlots()[0]
			h.advance(21 * time.Minute)
			h.settle(t) // the recycle is refused at t
			h.advance(tc.after)
			h.settle(t)
			tries := 0
			for _, id := range a.snapshot().removed {
				if id == warm.RunnerID {
					tries++
				}
			}
			if tries != tc.tries {
				t.Errorf("%d removals of runner %d asked, want %d", tries, warm.RunnerID, tc.tries)
			}
			if _, stopped := h.sys.calls(); len(stopped) != 0 {
				t.Errorf("a runner GitHub would not remove was stopped: %v", stopped)
			}
		})
	}
}

// TestLaneWarmRecycleNeedsAnActiveUnitAndItsStartTime: an unreadable start time recycles nothing
// (and says so), and a unit still in its prepare is not even asked about, since its timestamp is
// the previous run's.
func TestLaneWarmRecycleNeedsAnActiveUnitAndItsStartTime(t *testing.T) {
	h, _ := warmLane(t)
	h.advance(21 * time.Minute)
	h.sys.mu.Lock()
	h.sys.sinceErr = errBoom
	h.sys.mu.Unlock()
	h.settle(t)
	if _, stopped := h.sys.calls(); len(stopped) != 0 || !h.log.has("unit start times unreadable") {
		t.Fatalf("stopped %v; log:\n%s", stopped, h.log.all())
	}
	h.sys.mu.Lock()
	h.sys.sinceErr, h.sys.sinceAsked = nil, nil
	h.sys.mu.Unlock()
	h.sys.set("example-ci-ci@1.service", "activating")
	h.sys.set("example-ci-ci@2.service", "activating")
	h.settle(t)
	h.sys.mu.Lock()
	asked := h.sys.sinceAsked
	h.sys.mu.Unlock()
	if _, stopped := h.sys.calls(); len(stopped) != 0 || len(asked) != 0 {
		t.Errorf("stopped %v, asked the start time of %v", stopped, asked)
	}
}

func TestQueueRecordListsEveryTrackedSetByKindInKeyOrder(t *testing.T) {
	h := newHarness(t, userConfig())
	path := filepath.Join(h.run, queueFile)
	zeta, alphaCI, alphaQAE := SetKey{"example/zeta", kindCI}, SetKey{"example/alpha", kindCI}, SetKey{"example/alpha", kindQAE}
	for _, key := range []SetKey{zeta, alphaCI, alphaQAE, {"example/quiet", kindCI}} {
		h.lane.addSet(key, 1, h.api(t, key.Target))
	}

	// A set the lane does not track writes nothing, and nil statistics write nothing.
	h.lane.recordStatistics(SetKey{"example/gone", kindCI}, &scaleset.RunnerScaleSetStatistic{TotalAssignedJobs: 9})
	h.lane.recordStatistics(zeta, nil)
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		t.Fatalf("queue.json written without statistics of a tracked set: %v", err)
	}

	h.lane.recordStatistics(zeta, &scaleset.RunnerScaleSetStatistic{TotalAssignedJobs: 1, TotalRunningJobs: 1})
	h.lane.recordStatistics(alphaQAE, &scaleset.RunnerScaleSetStatistic{TotalAssignedJobs: 2})
	h.advance(90 * time.Second)
	h.lane.recordStatistics(alphaCI, &scaleset.RunnerScaleSetStatistic{TotalAssignedJobs: 3, TotalRunningJobs: 2, TotalIdleRunners: 4})
	body, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	// The set with no statistics yet is left out; no target, id or other count is written.
	want := `{"version":1,"updated_at":"2026-01-01T12:01:30Z","sets":[` +
		`{"kind":"ci","assigned":3,"running":2,"min_runners":0,"warm_instances":[]},` +
		`{"kind":"qae","assigned":2,"running":0,"min_runners":0,"warm_instances":[]},` +
		`{"kind":"ci","assigned":1,"running":1,"min_runners":0,"warm_instances":[]}]}` + "\n"
	if string(body) != want {
		t.Fatalf("queue.json = %s\nwant         %s", body, want)
	}
	if info, err := os.Lstat(path); err != nil || info.Mode().Perm() != 0o600 || !info.Mode().IsRegular() {
		t.Fatalf("queue.json mode %v, %v", info.Mode(), err)
	}

	// A dropped set leaves the next record.
	h.lane.removeSet(zeta)
	h.lane.recordStatistics(alphaCI, &scaleset.RunnerScaleSetStatistic{TotalAssignedJobs: 0})
	if body, _ := os.ReadFile(path); strings.Count(string(body), `"kind"`) != 2 {
		t.Fatalf("queue.json after the set was dropped = %s", body)
	}
}

func TestQueueRecordCarriesTheWarmPool(t *testing.T) {
	cfg := orgConfig()
	cfg.Budget.MinRunners = 2
	h := newHarness(t, cfg)
	a := h.api(t, "example")
	ci := SetKey{"example", kindCI}
	h.lane.addSet(ci, 41, a)
	h.lane.addSet(SetKey{"example", kindQAE}, 42, a)
	// Idle ci slots: 1 oldest, 2 and 4 started in the same second, 3 newest; 5 busy. The pool of 2
	// keeps what planIdleStops would not stop: 3 and, of the tie, the higher instance 4.
	t0 := h.now
	h.lane.mu.Lock()
	for n, since := range map[int]time.Time{1: t0, 2: t0.Add(5 * time.Second), 3: t0.Add(9 * time.Second), 4: t0.Add(5 * time.Second)} {
		h.lane.slots[slotRef{kindCI, n}] = &Slot{Kind: kindCI, Instance: n, Set: ci, Phase: PhaseIdle, Since: since}
	}
	h.lane.slots[slotRef{kindCI, 5}] = &Slot{Kind: kindCI, Instance: 5, Set: ci, Phase: PhaseBusy, Since: t0.Add(time.Minute)}
	h.lane.mu.Unlock()
	stops := planIdleStops(PlanInput{Now: t0.Add(time.Hour), IdleStop: time.Minute,
		Sets: []SetStatus{{Key: ci, Known: true, MinRunners: 2}}, Occupied: h.lane.trackedSlots()})
	var stopped []int
	for _, s := range stops {
		stopped = append(stopped, s.Instance)
	}
	sort.Ints(stopped)
	if !reflect.DeepEqual(stopped, []int{1, 2}) {
		t.Fatalf("planIdleStops stops %v, want [1 2]", stopped)
	}
	h.lane.recordStatistics(SetKey{"example", kindQAE}, &scaleset.RunnerScaleSetStatistic{TotalAssignedJobs: 1})
	h.lane.recordStatistics(SetKey{"example", kindCI}, &scaleset.RunnerScaleSetStatistic{TotalAssignedJobs: 5, TotalRunningJobs: 3})
	body, err := os.ReadFile(filepath.Join(h.run, queueFile))
	if err != nil {
		t.Fatal(err)
	}
	var rec queueRecord
	if err := json.Unmarshal(body, &rec); err != nil {
		t.Fatal(err)
	}
	want := []queueSet{{Kind: kindCI, Assigned: 5, Running: 3, MinRunners: 2, WarmInstances: []int{3, 4}},
		{Kind: kindQAE, Assigned: 1, WarmInstances: []int{}}}
	if !reflect.DeepEqual(rec.Sets, want) {
		t.Fatalf("sets = %+v", rec.Sets)
	}
}

func TestJobHistoryRecordsWaitTimesBoundedAndSurvivesARestart(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	s := h.lane.trackedSlots()[0]
	key := SetKey{"example", kindCI}
	path := filepath.Join(h.run, jobsFile)
	queued := time.Date(2026, 1, 1, 11, 58, 0, 500_000_000, time.UTC)
	h.lane.jobStarted(key, &scaleset.JobStarted{
		RunnerName: s.RunnerName,
		JobMessageBase: scaleset.JobMessageBase{
			OwnerName: "example", RepositoryName: "widgets", JobDisplayName: "build", WorkflowRunID: 123, JobID: "456",
			QueueTime: queued, ScaleSetAssignTime: queued.Add(30 * time.Second),
		},
	})
	// A name the page cannot show still records the timing, without the job's fields.
	h.lane.jobStarted(key, &scaleset.JobStarted{
		RunnerName:     s.RunnerName,
		JobMessageBase: scaleset.JobMessageBase{OwnerName: "example", RepositoryName: "widgets", JobDisplayName: "bad\nname", WorkflowRunID: 7, JobID: "8"},
	})
	// A runner the listener does not track is not recorded.
	h.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: "someone-else"})
	body, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	want := `{"version":1,"jobs":[` +
		`{"kind":"ci","instance":1,"runner_name":"` + s.RunnerName + `","repository":"example/widgets","name":"build","run_id":123,"job_id":"456",` +
		`"queued_at":"2026-01-01T11:58:00Z","scale_set_assigned_at":"2026-01-01T11:58:30Z","started_at":"2026-01-01T12:00:00Z"},` +
		`{"kind":"ci","instance":1,"runner_name":"` + s.RunnerName + `","started_at":"2026-01-01T12:00:00Z"}]}` + "\n"
	if string(body) != want {
		t.Fatalf("jobs.json = %s\nwant        %s", body, want)
	}
	if info, err := os.Lstat(path); err != nil || info.Mode().Perm() != 0o600 {
		t.Fatalf("jobs.json mode %v, %v", info.Mode(), err)
	}

	// The history keeps the newest maxJobHistory jobs.
	for i := 0; i < maxJobHistory; i++ {
		h.lane.jobStarted(key, &scaleset.JobStarted{
			RunnerName:     s.RunnerName,
			JobMessageBase: scaleset.JobMessageBase{OwnerName: "example", RepositoryName: "widgets", JobDisplayName: fmt.Sprintf("job %d", i)},
		})
	}
	var rec jobsRecord
	body, _ = os.ReadFile(path)
	if err := json.Unmarshal(body, &rec); err != nil {
		t.Fatal(err)
	}
	if len(rec.Jobs) != maxJobHistory || rec.Jobs[0].Repository != "example/widgets" || rec.Jobs[0].Name != "job 0" ||
		rec.Jobs[maxJobHistory-1].Name != fmt.Sprintf("job %d", maxJobHistory-1) {
		t.Fatalf("history of %d jobs, first %+v", len(rec.Jobs), rec.Jobs[0])
	}

	// A restart takes the history up and appends to it.
	restarted := newLane(h.lane.cfg, h.run, h.sys, h.host, h.lane.newAPI, h.log.logf)
	restarted.now = h.lane.now
	restarted.rebuild()
	restarted.jobStarted(key, &scaleset.JobStarted{
		RunnerName:     s.RunnerName,
		JobMessageBase: scaleset.JobMessageBase{OwnerName: "example", RepositoryName: "widgets", JobDisplayName: "after restart"},
	})
	body, _ = os.ReadFile(path)
	if err := json.Unmarshal(body, &rec); err != nil {
		t.Fatal(err)
	}
	if len(rec.Jobs) != maxJobHistory || rec.Jobs[0].Name != "job 1" || rec.Jobs[maxJobHistory-1].Name != "after restart" {
		t.Fatalf("history after a restart: %d jobs, first %+v, last %+v", len(rec.Jobs), rec.Jobs[0], rec.Jobs[len(rec.Jobs)-1])
	}

	// A malformed file is ignored at start and replaced by the next job.
	if err := os.WriteFile(path, []byte("{not json"), 0o600); err != nil {
		t.Fatal(err)
	}
	again := newLane(h.lane.cfg, h.run, h.sys, h.host, h.lane.newAPI, h.log.logf)
	again.now = h.lane.now
	again.rebuild()
	if !h.log.has("job history " + path + " ignored") {
		t.Fatalf("no log line for the ignored history:\n%s", h.log.all())
	}
	again.jobStarted(key, &scaleset.JobStarted{RunnerName: s.RunnerName})
	body, _ = os.ReadFile(path)
	if err := json.Unmarshal(body, &rec); err != nil || len(rec.Jobs) != 1 {
		t.Fatalf("history after a malformed file = %s (%v)", body, err)
	}
}

// jobsJSON is the run dir's jobs.json as written.
func jobsJSON(t *testing.T, run string) string {
	t.Helper()
	body, err := os.ReadFile(filepath.Join(run, jobsFile))
	if err != nil {
		t.Fatal(err)
	}
	return string(body)
}

func TestJobHistoryRecordsWhenAJobFinished(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	s := h.lane.trackedSlots()[0]
	key := SetKey{"example", kindCI}
	h.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: s.RunnerName})
	h.advance(10 * time.Minute)
	// A completion for a runner the listener does not track changes nothing.
	h.lane.jobCompleted(key, &scaleset.JobCompleted{RunnerName: "someone-else", JobMessageBase: scaleset.JobMessageBase{FinishTime: t0}})
	h.lane.jobCompleted(key, &scaleset.JobCompleted{
		RunnerName: s.RunnerName, Result: "succeeded",
		JobMessageBase: scaleset.JobMessageBase{FinishTime: t0.Add(9*time.Minute + 30*time.Second + 700*time.Millisecond)},
	})
	want := `{"version":1,"jobs":[{"kind":"ci","instance":1,"runner_name":"` + s.RunnerName + `",` +
		`"started_at":"2026-01-01T12:00:00Z","finished_at":"2026-01-01T12:09:30Z"}]}` + "\n"
	if got := jobsJSON(t, h.run); got != want {
		t.Fatalf("jobs.json = %s\nwant        %s", got, want)
	}
}

func TestJobHistoryFinishWithoutAFinishTimeUsesTheListenerClock(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	s := h.lane.trackedSlots()[0]
	key := SetKey{"example", kindCI}
	h.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: s.RunnerName})
	h.advance(5 * time.Minute)
	h.lane.jobCompleted(key, &scaleset.JobCompleted{RunnerName: s.RunnerName, Result: "failed"})
	want := `{"version":1,"jobs":[{"kind":"ci","instance":1,"runner_name":"` + s.RunnerName + `",` +
		`"started_at":"2026-01-01T12:00:00Z","finished_at":"2026-01-01T12:05:00Z"}]}` + "\n"
	if got := jobsJSON(t, h.run); got != want {
		t.Fatalf("jobs.json = %s\nwant        %s", got, want)
	}
}

func TestJobHistoryCompletionWithoutAStartAddsTheJobAndALateStartFillsItIn(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	s := h.lane.trackedSlots()[0]
	key := SetKey{"example", kindCI}
	queued := time.Date(2026, 1, 1, 11, 50, 0, 0, time.UTC)
	base := scaleset.JobMessageBase{
		OwnerName: "example", RepositoryName: "widgets", JobDisplayName: "build", WorkflowRunID: 123, JobID: "456",
		QueueTime: queued, ScaleSetAssignTime: queued.Add(time.Minute), RunnerAssignTime: queued.Add(2 * time.Minute),
		FinishTime: queued.Add(8 * time.Minute),
	}
	h.advance(15 * time.Minute)
	h.lane.jobCompleted(key, &scaleset.JobCompleted{RunnerName: s.RunnerName, Result: "succeeded", JobMessageBase: base})
	want := `{"version":1,"jobs":[{"kind":"ci","instance":1,"runner_name":"` + s.RunnerName + `",` +
		`"repository":"example/widgets","name":"build","run_id":123,"job_id":"456",` +
		`"queued_at":"2026-01-01T11:50:00Z","scale_set_assigned_at":"2026-01-01T11:51:00Z","runner_assigned_at":"2026-01-01T11:52:00Z",` +
		`"started_at":"2026-01-01T11:52:00Z","finished_at":"2026-01-01T11:58:00Z"}]}` + "\n"
	if got := jobsJSON(t, h.run); got != want {
		t.Fatalf("jobs.json after the completion = %s\nwant        %s", got, want)
	}
	// The JobStarted heard afterwards fills in the same entry: no second one, the finish kept,
	// and its start not the listener's clock, which is past the finish.
	h.advance(time.Minute)
	h.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: s.RunnerName, JobMessageBase: base})
	if got := jobsJSON(t, h.run); got != want {
		t.Fatalf("jobs.json after the late start = %s\nwant        %s", got, want)
	}

	// Without GitHub's times the completion's entry starts and finishes at the listener's clock,
	// and a late start without them leaves it so.
	h2, _ := startedLane(t, orgConfig(), 1)
	s2 := h2.lane.trackedSlots()[0]
	h2.lane.jobCompleted(key, &scaleset.JobCompleted{RunnerName: s2.RunnerName})
	h2.advance(time.Minute)
	h2.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: s2.RunnerName, JobMessageBase: scaleset.JobMessageBase{
		OwnerName: "example", RepositoryName: "widgets", JobDisplayName: "test", QueueTime: queued,
	}})
	want = `{"version":1,"jobs":[{"kind":"ci","instance":1,"runner_name":"` + s2.RunnerName + `",` +
		`"repository":"example/widgets","name":"test","queued_at":"2026-01-01T11:50:00Z",` +
		`"started_at":"2026-01-01T12:00:00Z","finished_at":"2026-01-01T12:00:00Z"}]}` + "\n"
	if got := jobsJSON(t, h2.run); got != want {
		t.Fatalf("jobs.json = %s\nwant        %s", got, want)
	}
}

func TestJobHistoryKeepsFinishTimesAcrossARestartAndALateStartStillFillsTheEntry(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	s := h.lane.trackedSlots()[0]
	key := SetKey{"example", kindCI}
	h.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: s.RunnerName})
	h.advance(3 * time.Minute)
	h.lane.jobCompleted(key, &scaleset.JobCompleted{RunnerName: s.RunnerName})

	restarted := newLane(h.lane.cfg, h.run, h.sys, h.host, h.lane.newAPI, h.log.logf)
	restarted.now = h.lane.now
	restarted.rebuild()
	if len(restarted.jobs) != 1 || restarted.jobs[0].FinishedAt != "2026-01-01T12:03:00Z" {
		t.Fatalf("history loaded at start: %+v", restarted.jobs)
	}
	// A start heard after the restart for the runner whose job already finished is that job's late
	// start: it fills the saved entry in (GitHub's runner time becomes the start), no second entry.
	h.advance(time.Minute)
	assigned := time.Date(2026, 1, 1, 11, 59, 30, 0, time.UTC)
	restarted.jobStarted(key, &scaleset.JobStarted{RunnerName: s.RunnerName,
		JobMessageBase: scaleset.JobMessageBase{RunnerAssignTime: assigned}})
	want := `{"version":1,"jobs":[` +
		`{"kind":"ci","instance":1,"runner_name":"` + s.RunnerName + `","runner_assigned_at":"2026-01-01T11:59:30Z",` +
		`"started_at":"2026-01-01T11:59:30Z","finished_at":"2026-01-01T12:03:00Z"}]}` + "\n"
	if got := jobsJSON(t, h.run); got != want {
		t.Fatalf("jobs.json = %s\nwant        %s", got, want)
	}
}

func TestJobHistoryCompletionWithAFinishButNoRunnerTimeNeverStartsAfterIt(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	s := h.lane.trackedSlots()[0]
	h.advance(10 * time.Minute)
	finish := time.Date(2026, 1, 1, 12, 4, 0, 0, time.UTC)
	h.lane.jobCompleted(SetKey{"example", kindCI}, &scaleset.JobCompleted{RunnerName: s.RunnerName,
		JobMessageBase: scaleset.JobMessageBase{FinishTime: finish}})
	want := `{"version":1,"jobs":[{"kind":"ci","instance":1,"runner_name":"` + s.RunnerName + `",` +
		`"started_at":"2026-01-01T12:04:00Z","finished_at":"2026-01-01T12:04:00Z"}]}` + "\n"
	if got := jobsJSON(t, h.run); got != want {
		t.Fatalf("jobs.json = %s\nwant        %s", got, want)
	}
}

// retireSlot ends the lane's only slot the way a short job ends it: the unit runs its job and its
// cleanup and is inactive before the listener hears of the job, so reconcile forgets the slot.
func retireSlot(t *testing.T, h *harness) Slot {
	t.Helper()
	s := h.lane.trackedSlots()[0]
	if err := removeSlotFiles(h.run, kindCI, 1); err != nil {
		t.Fatal(err)
	}
	h.sys.set("example-ci-ci@1.service", "inactive")
	h.lane.setAssigned(SetKey{"example", kindCI}, 0)
	h.settle(t)
	if got := h.lane.trackedSlots(); len(got) != 0 {
		t.Fatalf("the slot is still tracked: %+v", got)
	}
	return s
}

func TestJobHistoryRecordsLateEventsForARetiredRunner(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	key := SetKey{"example", kindCI}
	s := retireSlot(t, h)
	h.advance(14 * time.Minute)
	assigned := time.Date(2026, 1, 1, 12, 0, 40, 0, time.UTC)
	base := scaleset.JobMessageBase{
		OwnerName: "example", RepositoryName: "widgets", JobDisplayName: "lint", WorkflowRunID: 123, JobID: "456",
		QueueTime: assigned.Add(-20 * time.Second), ScaleSetAssignTime: assigned.Add(-10 * time.Second), RunnerAssignTime: assigned,
	}
	h.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: s.RunnerName, JobMessageBase: base})
	base.FinishTime = assigned.Add(17 * time.Second)
	h.lane.jobCompleted(key, &scaleset.JobCompleted{RunnerName: s.RunnerName, Result: "succeeded", JobMessageBase: base})
	// The start is GitHub's runner-assigned time, not the listener's clock 14 minutes later.
	want := `{"version":1,"jobs":[{"kind":"ci","instance":1,"runner_name":"` + s.RunnerName + `",` +
		`"repository":"example/widgets","name":"lint","run_id":123,"job_id":"456",` +
		`"queued_at":"2026-01-01T12:00:20Z","scale_set_assigned_at":"2026-01-01T12:00:30Z","runner_assigned_at":"2026-01-01T12:00:40Z",` +
		`"started_at":"2026-01-01T12:00:40Z","finished_at":"2026-01-01T12:00:57Z"}]}` + "\n"
	if got := jobsJSON(t, h.run); got != want {
		t.Fatalf("jobs.json = %s\nwant        %s", got, want)
	}
	// Only the history: no assignment file, no slot, no log claiming the runner is unknown.
	if _, err := os.Stat(slotDir(h.run, kindCI, 1)); !os.IsNotExist(err) {
		t.Errorf("a late start wrote into the freed slot's directory: %v", err)
	}
	if got := h.lane.trackedSlots(); len(got) != 0 {
		t.Errorf("a late event tracked a slot again: %+v", got)
	}
	if !h.log.has("late start of job \"lint\"") || !h.log.has("late completion of job \"lint\"") || h.log.has("does not track") {
		t.Errorf("log:\n%s", h.log.all())
	}

	// A completion alone (its start never heard) adds the entry from GitHub's times.
	h2, _ := startedLane(t, orgConfig(), 1)
	s2 := retireSlot(t, h2)
	h2.lane.jobCompleted(key, &scaleset.JobCompleted{RunnerName: s2.RunnerName, JobMessageBase: base})
	want = `{"version":1,"jobs":[{"kind":"ci","instance":1,"runner_name":"` + s2.RunnerName + `",` +
		`"repository":"example/widgets","name":"lint","run_id":123,"job_id":"456",` +
		`"queued_at":"2026-01-01T12:00:20Z","scale_set_assigned_at":"2026-01-01T12:00:30Z","runner_assigned_at":"2026-01-01T12:00:40Z",` +
		`"started_at":"2026-01-01T12:00:40Z","finished_at":"2026-01-01T12:00:57Z"}]}` + "\n"
	if got := jobsJSON(t, h2.run); got != want {
		t.Fatalf("jobs.json = %s\nwant        %s", got, want)
	}
}

func TestJobHistoryIgnoresRunnersNeverTrackedAndRetiredTooLongAgo(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	key := SetKey{"example", kindCI}
	h.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: "someone-else"})
	h.lane.jobCompleted(key, &scaleset.JobCompleted{RunnerName: "someone-else"})
	if _, err := os.Stat(filepath.Join(h.run, jobsFile)); !os.IsNotExist(err) {
		t.Fatalf("jobs.json written for a runner never tracked: %v", err)
	}
	if !h.log.has("started on runner someone-else, which this listener does not track") ||
		!h.log.has("on runner someone-else, which this listener does not track") {
		t.Errorf("log:\n%s", h.log.all())
	}

	s := retireSlot(t, h)
	h.advance(retiredKeep + time.Second)
	h.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: s.RunnerName})
	h.lane.jobCompleted(key, &scaleset.JobCompleted{RunnerName: s.RunnerName})
	if _, err := os.Stat(filepath.Join(h.run, jobsFile)); !os.IsNotExist(err) {
		t.Fatalf("jobs.json written for a runner retired past retiredKeep: %v", err)
	}
	if !h.log.has("started on runner " + s.RunnerName + ", which this listener does not track") {
		t.Errorf("log:\n%s", h.log.all())
	}
}

func TestRetiredRunnersExpireAndStayBounded(t *testing.T) {
	h := newHarness(t, orgConfig())
	retire := func(name string, n int) {
		h.lane.mu.Lock()
		defer h.lane.mu.Unlock()
		h.lane.retire(&Slot{Kind: kindCI, Instance: n, RunnerName: name})
	}
	retired := func(name string) bool {
		h.lane.mu.Lock()
		defer h.lane.mu.Unlock()
		_, ok := h.lane.retiredRunner(name)
		return ok
	}
	retire("old", 1)
	h.advance(retiredKeep + time.Second)
	retire("new", 2)
	h.lane.mu.Lock()
	_, kept := h.lane.retired["old"]
	h.lane.mu.Unlock()
	if kept || !retired("new") {
		t.Fatalf("after retiredKeep: old kept %v, new found %v", kept, retired("new"))
	}
	for i := 0; i < maxRetired+10; i++ {
		h.advance(time.Millisecond)
		retire(fmt.Sprintf("r%d", i), 1)
	}
	h.lane.mu.Lock()
	n := len(h.lane.retired)
	h.lane.mu.Unlock()
	if n != maxRetired || retired("new") || retired("r9") || !retired("r10") || !retired(fmt.Sprintf("r%d", maxRetired+9)) {
		t.Fatalf("%d retired runners kept, want the newest %d", n, maxRetired)
	}
}

// queueJSON is the run dir's queue.json as written.
func queueJSON(t *testing.T, run string) queueRecord {
	t.Helper()
	body, err := os.ReadFile(filepath.Join(run, queueFile))
	if err != nil {
		t.Fatal(err)
	}
	var rec queueRecord
	if err := json.Unmarshal(body, &rec); err != nil {
		t.Fatal(err)
	}
	return rec
}

func TestReconcileRewritesQueueRecordWhenTheWarmPoolChanges(t *testing.T) {
	h, _ := warmLane(t)
	ci := SetKey{"example", kindCI}
	h.settle(t)
	if _, err := os.Stat(filepath.Join(h.run, queueFile)); !os.IsNotExist(err) {
		t.Fatalf("queue.json written before any statistics: %v", err)
	}
	h.lane.recordStatistics(ci, &scaleset.RunnerScaleSetStatistic{})
	if got := queueJSON(t, h.run); got.UpdatedAt != "2026-01-01T12:00:00Z" || !reflect.DeepEqual(got.Sets[0].WarmInstances, []int{1, 2}) {
		t.Fatalf("queue.json = %+v", got)
	}

	// Nothing changed: reconcile leaves the file as it was.
	h.advance(10 * time.Second)
	h.settle(t)
	if got := queueJSON(t, h.run); got.UpdatedAt != "2026-01-01T12:00:00Z" {
		t.Fatalf("queue.json rewritten with nothing changed: %+v", got)
	}

	// Slot 1 takes the set's assigned job: the next reconcile drops it from the warm pool and starts
	// slot 3 to refill it; the reconcile after, with slot 3 up, names it. No statistics arrive between.
	h.lane.setAssigned(ci, 1)
	h.lane.jobStarted(ci, &scaleset.JobStarted{RunnerName: h.lane.trackedSlots()[0].RunnerName})
	h.advance(5 * time.Second)
	h.settle(t)
	if got := queueJSON(t, h.run); got.UpdatedAt != "2026-01-01T12:00:15Z" || !reflect.DeepEqual(got.Sets[0].WarmInstances, []int{2}) {
		t.Fatalf("queue.json after a warm slot took a job = %+v", got)
	}
	h.advance(5 * time.Second)
	h.settle(t)
	got := queueJSON(t, h.run)
	if got.UpdatedAt != "2026-01-01T12:00:20Z" || !reflect.DeepEqual(got.Sets[0].WarmInstances, []int{2, 3}) {
		t.Fatalf("queue.json after the refill started = %+v", got)
	}
	// The statistics are kept as GitHub last sent them.
	if want := (queueSet{Kind: kindCI, MinRunners: 2, WarmInstances: []int{2, 3}}); !reflect.DeepEqual(got.Sets, []queueSet{want}) {
		t.Fatalf("sets = %+v", got.Sets)
	}
}

func TestJobHistoryMovesAFinishedJobToTheEndSoTheNewestEntriesCarryIt(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	s := h.lane.trackedSlots()[0]
	key := SetKey{"example", kindCI}
	h.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: s.RunnerName})
	// Three later starts on other runners (as if on other slots), then the first job finishes.
	h.lane.recMu.Lock()
	for n := 0; n < 3; n++ {
		h.lane.jobs = append(h.lane.jobs, jobTiming{Kind: kindCI, Instance: 2, RunnerName: fmt.Sprintf("other-%d", n), StartedAt: "2026-01-01T12:00:00Z"})
	}
	h.lane.recMu.Unlock()
	h.advance(time.Minute)
	h.lane.jobCompleted(key, &scaleset.JobCompleted{RunnerName: s.RunnerName})
	var rec jobsRecord
	if err := json.Unmarshal([]byte(jobsJSON(t, h.run)), &rec); err != nil {
		t.Fatal(err)
	}
	last := rec.Jobs[len(rec.Jobs)-1]
	if len(rec.Jobs) != 4 || last.RunnerName != s.RunnerName || last.FinishedAt != "2026-01-01T12:01:00Z" {
		t.Fatalf("jobs.json order = %+v", rec.Jobs)
	}
}

func TestJobHistoryALateStartMovesTheFinishedEntryToTheEnd(t *testing.T) {
	h, _ := startedLane(t, orgConfig(), 1)
	s := h.lane.trackedSlots()[0]
	key := SetKey{"example", kindCI}
	h.lane.jobCompleted(key, &scaleset.JobCompleted{RunnerName: s.RunnerName})
	h.lane.recMu.Lock()
	for n := 0; n < 2; n++ {
		h.lane.jobs = append(h.lane.jobs, jobTiming{Kind: kindCI, Instance: 2, RunnerName: fmt.Sprintf("other-%d", n), StartedAt: "2026-01-01T12:00:00Z"})
	}
	h.lane.recMu.Unlock()
	assigned := time.Date(2026, 1, 1, 11, 59, 0, 0, time.UTC)
	h.lane.jobStarted(key, &scaleset.JobStarted{RunnerName: s.RunnerName, JobMessageBase: scaleset.JobMessageBase{RunnerAssignTime: assigned}})
	var rec jobsRecord
	if err := json.Unmarshal([]byte(jobsJSON(t, h.run)), &rec); err != nil {
		t.Fatal(err)
	}
	last := rec.Jobs[len(rec.Jobs)-1]
	if len(rec.Jobs) != 3 || last.RunnerName != s.RunnerName || last.StartedAt != "2026-01-01T11:59:00Z" || last.FinishedAt == "" {
		t.Fatalf("jobs.json order = %+v", rec.Jobs)
	}
}
