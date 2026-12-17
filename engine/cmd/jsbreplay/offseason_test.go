package main

import (
	"reflect"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/offseason"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

func TestOffseasonPhasesWireRealPorts(t *testing.T) {
	for name, want := range map[string]phaseFunc{
		"end-season": offseason.EndSeason,
		"camp":       offseason.Camp,
	} {
		got := offseasonPhases[name]
		if reflect.ValueOf(got).Pointer() != reflect.ValueOf(want).Pointer() {
			t.Errorf("offseasonPhases[%q] is not the real port", name)
		}
	}
}

func TestOffseasonSiteLookup(t *testing.T) {
	const own = "offseason.retireRoll"
	want, ok := offseasonDrawSites[own]
	if !ok {
		t.Fatalf("%q is not in the offseason draw sites", own)
	}
	if got := offseasonSite(own); got != want {
		t.Errorf("offseasonSite(%q) = %q, want %q", own, got, want)
	}
	found := false
	for caller, fn := range sim.DrawSites {
		if _, both := offseasonDrawSites[caller]; both || fn == "" {
			continue
		}
		found = true
		if got := offseasonSite(caller); got != fn {
			t.Errorf("offseasonSite(%q) = %q, want the sim value %q", caller, got, fn)
		}
		break
	}
	if !found {
		t.Fatal("no sim draw site outside the offseason map")
	}
	if got := offseasonSite("offseason.noSuchRoll"); got != "" {
		t.Errorf("offseasonSite of an unknown caller = %q, want empty", got)
	}
}
