package calibrate

import (
	"errors"
	"path/filepath"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/validate"
)

func TestProcessZipSkipReasons(t *testing.T) {
	okValidate := func(string, int, uint64, bundle.GameType) (validate.Report, error) {
		return validate.Report{}, nil
	}

	// Missing zip -> extract error, reason prefixed "extract: ".
	missing := filepath.Join(t.TempDir(), "nope.zip")
	_, skip := processZip(missing, bundle.GameTypeRegular, 1, 1, okValidate)
	if skip == nil || !strings.HasPrefix(skip.Reason, "extract: ") || skip.Path != missing {
		t.Errorf("extract skip = %+v", skip)
	}

	// Validate error -> reason "validate: boom".
	good := filepath.Join(t.TempDir(), "good_reg-sim.zip")
	makeZip(t, good, fullTriple())
	boom := func(string, int, uint64, bundle.GameType) (validate.Report, error) {
		return validate.Report{}, errors.New("boom")
	}
	_, skip = processZip(good, bundle.GameTypeRegular, 1, 1, boom)
	if skip == nil || skip.Reason != "validate: boom" {
		t.Errorf("validate skip = %+v", skip)
	}

	// Unwritable temp dir -> "mkdir temp: ...".
	t.Setenv("TMPDIR", filepath.Join(t.TempDir(), "does-not-exist"))
	_, skip = processZip(good, bundle.GameTypeRegular, 1, 1, okValidate)
	if skip == nil || !strings.HasPrefix(skip.Reason, "mkdir temp: ") {
		t.Errorf("mkdir skip = %+v", skip)
	}
}

func TestOriginShareDivides(t *testing.T) {
	if got := originShare(1, 4); got != 0.25 {
		t.Errorf("originShare(1,4) = %v, want 0.25", got)
	}
	if got := originShare(3, 0); got != 0 {
		t.Errorf("originShare(3,0) = %v, want 0", got)
	}
}
