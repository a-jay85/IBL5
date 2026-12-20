package backup

import "testing"

func TestFieldGoalRating(t *testing.T) {
	tests := []struct {
		name string
		p    PlrPlayer
		want int
	}{
		{"an injury cut the line but not the saved rating", PlrPlayer{RealLifeFGM: 386, RealLifeFGA: 784, RealLife3GM: 82, RealLife3GA: 209, RatingFGP: 54}, 53},
		{"an exact half rounds down", PlrPlayer{RealLifeFGM: 83, RealLifeFGA: 200, RatingFGP: 60}, 41},
		{"no two-point attempts keeps the saved rating", PlrPlayer{RealLife3GM: 2, RealLife3GA: 5, RealLifeFGM: 2, RealLifeFGA: 5, RatingFGP: 37}, 37},
	}
	for _, tt := range tests {
		if got := fieldGoalRating(tt.p); got != tt.want {
			t.Errorf("%s: fieldGoalRating = %d, want %d", tt.name, got, tt.want)
		}
		if got := toBundlePlayer(tt.p, PlbSlot{}, 0, nonMatchedLeagueParams{}).FGP; got != tt.want {
			t.Errorf("%s: bundle FGP = %d, want %d", tt.name, got, tt.want)
		}
	}
}
