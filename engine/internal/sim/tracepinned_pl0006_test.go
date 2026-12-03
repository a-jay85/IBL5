package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0006In is one capture input. The constructor draws no randoms, so rand
// must be empty. thisPtr only checks ret; Go has no engine pointer.
type pl0006In struct {
	Rand    *[]int `json:"rand"`
	ThisPtr *int64 `json:"this_ptr"`
}

// pl0006Out is one capture output: the constructor's return value and the six
// fields it leaves set.
type pl0006Out struct {
	Ret          *int64   `json:"ret"`
	HCAGuard     *int     `json:"hca_guard_4c18"`
	HCAMagnitude *float64 `json:"hca_mag_18b58"`
	Flag4c00     *float64 `json:"flag_4c00"`
	Flag6300     *int     `json:"flag_6300"`
	Flag3400     *int     `json:"flag_3400"`
	Flag4be4     *int     `json:"flag_4be4"`
}

// pl0006OutKeys is the exact out key set the test asserts. A capture that adds
// a key fails the decode, so no captured field goes unchecked.
var pl0006OutKeys = []string{
	"flag_3400", "flag_4be4", "flag_4c00", "flag_6300",
	"hca_guard_4c18", "hca_mag_18b58", "ret",
}

// decodePl0006Record decodes one record. It fails when rand holds a draw, when
// the out key set differs from pl0006OutKeys, or when any field is missing.
func decodePl0006Record(inRaw, outRaw json.RawMessage) (pl0006In, pl0006Out, error) {
	var in pl0006In
	var out pl0006Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if in.Rand == nil {
		return in, out, errors.New("capture in carries no rand list")
	}
	if len(*in.Rand) != 0 {
		return in, out, fmt.Errorf("capture in carries %d rand draws, the constructor takes none", len(*in.Rand))
	}
	if in.ThisPtr == nil {
		return in, out, errors.New("capture in carries no this_ptr")
	}
	var keys map[string]json.RawMessage
	if err := json.Unmarshal(outRaw, &keys); err != nil {
		return in, out, fmt.Errorf("decode out keys: %w", err)
	}
	got := make([]string, 0, len(keys))
	for k := range keys {
		got = append(got, k)
	}
	sort.Strings(got)
	if strings.Join(got, ",") != strings.Join(pl0006OutKeys, ",") {
		return in, out, fmt.Errorf("capture out keys %v, want %v", got, pl0006OutKeys)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	if out.Ret == nil || out.HCAGuard == nil || out.HCAMagnitude == nil ||
		out.Flag4c00 == nil || out.Flag6300 == nil || out.Flag3400 == nil || out.Flag4be4 == nil {
		return in, out, errors.New("capture out is missing a field")
	}
	return in, out, nil
}

func boolByte(b bool) int {
	if b {
		return 1
	}
	return 0
}

// TestTracePinnedPl0006EngineInit checks newEngineInit against every capture
// record with exact equality. ret == this_ptr is only a capture sanity check.
func TestTracePinnedPl0006EngineInit(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0006.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	got := newEngineInit()
	for i, rec := range c.Records {
		in, out, err := decodePl0006Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if *out.Ret != *in.ThisPtr {
			t.Errorf("record %d: ret %d, want this_ptr %d", i, *out.Ret, *in.ThisPtr)
		}
		checks := []struct {
			name      string
			got, want int
		}{
			{"hca_guard_4c18", boolByte(got.hcaGuard), *out.HCAGuard},
			{"flag_4be4", boolByte(got.fastBreakArmed), *out.Flag4be4},
			{"flag_6300", boolByte(got.deadBallFlag), *out.Flag6300},
			{"flag_3400", boolByte(got.flag3400), *out.Flag3400},
		}
		for _, ch := range checks {
			if ch.got != ch.want {
				t.Errorf("record %d: %s = %d, want %d", i, ch.name, ch.got, ch.want)
			}
		}
		if got.hcaMagnitude != *out.HCAMagnitude {
			t.Errorf("record %d: hca_mag_18b58 = %v, want %v", i, got.hcaMagnitude, *out.HCAMagnitude)
		}
		if got.scratchRand3 != *out.Flag4c00 {
			t.Errorf("record %d: flag_4c00 = %v, want %v", i, got.scratchRand3, *out.Flag4c00)
		}
	}
	t.Logf("pinned %d capture records", len(c.Records))
}

// TestEngineInitDrivesHCAAndOpening checks that hcaDelta and the period-1
// opening read newEngineInit, so the pinned values are the ones the sim uses.
func TestEngineInitDrivesHCAAndOpening(t *testing.T) {
	ei := newEngineInit()
	if got := hcaDelta(bundle.GameTypeRegular, true); got != ei.hcaMagnitude {
		t.Errorf("hcaDelta(home) = %v, want %v", got, ei.hcaMagnitude)
	}
	if got := hcaDelta(bundle.GameTypeRegular, false); got != -ei.hcaMagnitude {
		t.Errorf("hcaDelta(away) = %v, want %v", got, -ei.hcaMagnitude)
	}
	if ei.fastBreakArmed && periodOpeningOutcome(1) != possGameStart {
		t.Error("period 1 does not open armed while the constructor arms the flag")
	}
}

func TestPl0006DecodeRejectsBadRecords(t *testing.T) {
	const okOut = `{"ret":7,"hca_guard_4c18":1,"hca_mag_18b58":0.2,"flag_4c00":0,"flag_6300":1,"flag_3400":1,"flag_4be4":1}`
	cases := []struct {
		name, in, out, wantErr string
	}{
		{"well formed", `{"rand":[],"this_ptr":7}`, okOut, ""},
		{"missing rand", `{"this_ptr":7}`, okOut, "rand"},
		{"rand draw", `{"rand":[3],"this_ptr":7}`, okOut, "rand"},
		{"missing this_ptr", `{"rand":[]}`, okOut, "this_ptr"},
		{"missing key", `{"rand":[],"this_ptr":7}`, `{"ret":7,"hca_guard_4c18":1,"hca_mag_18b58":0.2,"flag_4c00":0,"flag_6300":1,"flag_3400":1}`, "keys"},
		{"extra key", `{"rand":[],"this_ptr":7}`, `{"ret":7,"hca_guard_4c18":1,"hca_mag_18b58":0.2,"flag_4c00":0,"flag_6300":1,"flag_3400":1,"flag_4be4":1,"flag_x":0}`, "keys"},
		{"null field", `{"rand":[],"this_ptr":7}`, `{"ret":7,"hca_guard_4c18":null,"hca_mag_18b58":0.2,"flag_4c00":0,"flag_6300":1,"flag_3400":1,"flag_4be4":1}`, "missing"},
	}
	for _, tc := range cases {
		_, _, err := decodePl0006Record(json.RawMessage(tc.in), json.RawMessage(tc.out))
		if tc.wantErr == "" {
			if err != nil {
				t.Errorf("%s: unexpected error %v", tc.name, err)
			}
			continue
		}
		if err == nil || !strings.Contains(err.Error(), tc.wantErr) {
			t.Errorf("%s: err = %v, want one naming %q", tc.name, err, tc.wantErr)
		}
	}
}
