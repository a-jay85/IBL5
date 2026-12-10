package calibrate

// StandIn describes one perturbable engine parameter: why it is a stand-in
// (not a pin), what values to sweep, and how to apply a candidate value to a
// calibrate.Options so the research walk can exercise it. The registry is
// default-DENY / safe-by-omission (ADR-0087 §2): only explicitly registered
// stand-ins are swept; everything else is pinned by its package const.
type StandIn struct {
	ID            string                      // stable key, e.g. "steal_turnover_scale"
	Term          string                      // fidelity term it is hypothesized to move
	Justification string                      // REQUIRED non-empty (ADR-0087 §2): why perturbable
	Sweep         []float64                   // candidate values (baseline first)
	Apply         func(o *Options, v float64) // writes the override pointer onto Options
}

// StandInRegistry returns the full set of currently-registered stand-ins.
// The list is the source of truth for the research walk (RunResearch) and its
// Justification CI gate (TestStandInRegistryJustified). To register a new
// stand-in: add an entry here with a non-empty Justification, at least two
// Sweep values (baseline first), and an Apply closure that sets the matching
// Options pointer. Do NOT register a stand-in without a Justification — the CI
// gate rejects it.
func StandInRegistry() []StandIn {
	ptr := func(v float64) *float64 { return &v }
	return []StandIn{
		{
			ID:   "steal_turnover_scale",
			Term: "steal_share",
			Justification: "Inert since the live-outcome-map port (engine/docs/j27-live-outcome-map-port.md): " +
				"no engine code reads Options.StealTurnoverScale. Before the port, " +
				"stealTurnoverScale (steal.go) was the dominant per-possession steal " +
				"probability coefficient. Calibrated from the J3 corpus target (8.9 steals/team " +
				"→ 1.69e-5) but plausibly off by ±15%: the archive gate is 17.8±0.7/g (both " +
				"teams) and the ending-mix steal-share gate is [8.0%, 9.0%]. Perturbable as a " +
				"research lever — the harness can quantify how much this scale moves the steal " +
				"ending-share and the TO-rate fidelity terms without re-running the full calibration.",
			Sweep: []float64{1.69e-5, 1.5e-5, 1.85e-5},
			Apply: func(o *Options, v float64) { o.StealTurnoverScale = ptr(v) },
		},
		{
			ID:   "non_steal_turnover_scale",
			Term: "non_steal_to_share",
			Justification: "Inert since the live-outcome-map port (engine/docs/j27-live-outcome-map-port.md): " +
				"no engine code reads Options.NonStealTurnoverScale. Before the port, " +
				"nonStealTurnoverScale (steal.go) drove independent (non-steal) " +
				"turnovers. Calibrated to 0.00175 to target non-steal TO endings ≈ 4.9±0.5% of " +
				"possessions, but the independent-TO rate is harder to measure from the J3 corpus " +
				"(it conflates offensive fouls). Perturbable as a research lever — the harness " +
				"isolates how this constant moves the non-steal ending-share independently of the " +
				"steal rate.",
			Sweep: []float64{0.00175, 0.00140, 0.00210},
			Apply: func(o *Options, v float64) { o.NonStealTurnoverScale = ptr(v) },
		},
		{
			ID:   "base_time_mid",
			Term: "pace",
			// One literal: Gremlins would mutate each + of a joined string, and none of
			// those mutants compile.
			Justification: "baseTimeMid (tempo.go) is the stored possession time of a bundle without the base-time inputs. It ships at 13.0, the floor of the routine's [13, 16] clamp, which every pl-0018 and pl-0019 capture record stores (ADR-0085). The sweep starts at that baseline and tests 16.0, the clamp ceiling and the old center, and 17.7, a retired center above the clamp, so it spans a pace range wide enough to clear noise. Perturbable as a research lever: the harness checks that some pace point lands above noise as a self-validation arm (ADR-0087 §4 base_time arm).",
			Sweep:         []float64{13.0, 16.0, 17.7},
			Apply:         func(o *Options, v float64) { o.BaseTimeMid = ptr(v) },
		},
	}
}
