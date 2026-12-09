package calibrate

import (
	"archive/zip"
	"bytes"
	"errors"
	"math"
	"os"
	"path/filepath"
	"testing"
)

// These tests pin exact values and zero-input guards that the identity-style
// tests in standings_test.go leave open, so Gremlins mutants of the
// decomposition helpers and extractOne cannot survive (ADR-0331).

func gremDSame(t *testing.T, name string, got, want []float64) {
	t.Helper()
	for i := range want {
		if math.IsNaN(got[i]) || math.IsInf(got[i], 0) || got[i] != want[i] {
			t.Errorf("%s[%d] = %v, want %v", name, i, got[i], want[i])
		}
	}
}

// A row with pf==0 or fga==0 must be dropped exactly like a poss==0 row.
func TestGremDPossCouplingDropsZeroPFAndFGA(t *testing.T) {
	base := []possRow{
		{season: "A", pf: 100, fga: 88, poss: 95},
		{season: "A", pf: 110, fga: 92, poss: 99},
		{season: "A", pf: 104, fga: 85, poss: 101},
	}
	v0, c0, s0 := decomposePossCoupling(base)
	want := []float64{v0, c0, s0}
	for _, bad := range []possRow{
		{season: "A", pf: 0, fga: 90, poss: 97},
		{season: "A", pf: 105, fga: 0, poss: 97},
	} {
		v, c, s := decomposePossCoupling(append(append([]possRow{}, base...), bad))
		gremDSame(t, "poss coupling", []float64{v, c, s}, want)
	}
}

// lnPoss = 1, 2, 4 in one season: mean 7/3, residuals -4/3, -1/3, 5/3,
// so Var(lnPoss) = (16+1+25)/9/3 = 14/9.
func TestGremDPossCouplingExactVariance(t *testing.T) {
	rows := []possRow{
		{season: "A", pf: 100, fga: 50, poss: math.Exp(1)},
		{season: "A", pf: 100, fga: 50, poss: math.Exp(2)},
		{season: "A", pf: 100, fga: 50, poss: math.Exp(4)},
	}
	varPoss, covPoss, covSpp := decomposePossCoupling(rows)
	if math.Abs(varPoss-14.0/9.0) > 1e-9 {
		t.Errorf("Var(lnPoss) = %v, want 14/9", varPoss)
	}
	// lnPPS is constant (pf/fga fixed), so both covariances are 0.
	if math.Abs(covPoss) > 1e-9 || math.Abs(covSpp) > 1e-9 {
		t.Errorf("covariances with a constant lnPPS = %v / %v, want 0", covPoss, covSpp)
	}
}

func TestGremDOrebIntensityDropsZeroPFAndFGA(t *testing.T) {
	base := []orebRow{
		{season: "A", orb: 12, poss: 95, pf: 100, fga: 88},
		{season: "A", orb: 15, poss: 99, pf: 110, fga: 92},
		{season: "A", orb: 9, poss: 101, pf: 104, fga: 85},
	}
	m0, v0, c0 := decomposeOrebIntensity(base)
	want := []float64{m0, v0, c0}
	for _, bad := range []orebRow{
		{season: "A", orb: 20, poss: 97, pf: 0, fga: 90},
		{season: "A", orb: 20, poss: 97, pf: 105, fga: 0},
	} {
		m, v, c := decomposeOrebIntensity(append(append([]orebRow{}, base...), bad))
		gremDSame(t, "oreb intensity", []float64{m, v, c}, want)
	}
}

func TestGremDGateContinuationDropsZeroPFAndFGA(t *testing.T) {
	base := []gateRow{
		{season: "A", g1: 0.5, g2: 0.4, prod: 0.2, pf: 100, fga: 88},
		{season: "A", g1: 0.6, g2: 0.5, prod: 0.3, pf: 110, fga: 92},
		{season: "A", g1: 0.4, g2: 0.45, prod: 0.18, pf: 104, fga: 85},
	}
	a, b, c, d, e, f, g := decomposeGateContinuation(base)
	want := []float64{a, b, c, d, e, f, g}
	for _, bad := range []gateRow{
		{season: "A", g1: 0.9, g2: 0.8, prod: 0.7, pf: 0, fga: 90},
		{season: "A", g1: 0.9, g2: 0.8, prod: 0.7, pf: 105, fga: 0},
	} {
		a, b, c, d, e, f, g := decomposeGateContinuation(append(append([]gateRow{}, base...), bad))
		gremDSame(t, "gate continuation", []float64{a, b, c, d, e, f, g}, want)
	}
}

// extractOne must surface a read error from the zip entry (here a CRC
// mismatch), never swallow it and report success.
func TestGremDExtractOneReturnsCopyError(t *testing.T) {
	dir := t.TempDir()
	zipPath := filepath.Join(dir, "corrupt.zip")
	payload := []byte("gremlins-extract-one-payload-0123456789")

	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	w, err := zw.CreateHeader(&zip.FileHeader{Name: "IBL5.plr", Method: zip.Store})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := w.Write(payload); err != nil {
		t.Fatal(err)
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	raw := buf.Bytes()
	i := bytes.Index(raw, payload)
	if i < 0 {
		t.Fatal("stored payload not found in archive bytes")
	}
	raw[i] ^= 0xFF // corrupt one stored byte so the CRC check fails at EOF
	if err := os.WriteFile(zipPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}

	zr, err := zip.OpenReader(zipPath)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = zr.Close() }()
	err = extractOne(zr.File[0], filepath.Join(dir, "out.plr"))
	if !errors.Is(err, zip.ErrChecksum) {
		t.Fatalf("extractOne on a corrupt entry = %v, want zip.ErrChecksum", err)
	}
}
