// Offseason replay: the adapter between jsbreplay and internal/offseason.
//
// Facts about that package this file relies on:
//   - offseason.Files holds two byte fields, PLR and LGE.
//   - offseason.EndSeason is func(Files, *rng.RNG) (Files, error).
//   - offseason.Camp is func(Files, *rng.RNG) (Files, error).
//   - The draw source is *rng.RNG.
//   - offseason.DrawSites maps each draw-taking caller to its JSB FUN_ address.

package main

import (
	"github.com/a-jay85/IBL5/engine/internal/offseason"
	"github.com/a-jay85/IBL5/engine/internal/rng"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

type phaseFunc func(offseason.Files, *rng.RNG) (offseason.Files, error)

var offseasonPhases = map[string]phaseFunc{
	"end-season": offseason.EndSeason,
	"camp":       offseason.Camp,
}

// offseasonDrawSites maps an offseason caller to its JSB FUN_ address.
var offseasonDrawSites = offseason.DrawSites

var offseasonSiteFn = offseasonSite

// offseasonSite looks in the offseason map first, then sim.DrawSites, because
// an offseason routine may call into the sim package.
func offseasonSite(caller string) string {
	if fn := offseasonDrawSites[caller]; fn != "" {
		return fn
	}
	return sim.DrawSites[caller]
}

type phaseRun struct {
	post      offseason.Files
	draws     []rng.Draw
	exhausted *rng.ExhaustedError
}

// runPhase plays one phase on the recorded values. Running out of values
// marks the run exhausted; any other panic propagates, as in replayGame.
func runPhase(fn phaseFunc, pre offseason.Files, values []int) (res phaseRun, err error) {
	rep, err := rng.NewReplay(values)
	if err != nil {
		return phaseRun{}, err
	}
	defer func() {
		if r := recover(); r != nil {
			ex, ok := r.(*rng.ExhaustedError)
			if !ok {
				panic(r)
			}
			res = phaseRun{draws: rep.Draws(), exhausted: ex}
			err = nil
		}
	}()
	post, err := fn(pre, rep)
	if err != nil {
		return phaseRun{}, err
	}
	return phaseRun{post: post, draws: rep.Draws()}, nil
}
