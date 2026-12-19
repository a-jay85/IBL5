package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// homeGateTeam holds the numbers on the home team's record that the home-gate
// step reads (parity row pl-0043). The seven ratings run on a small scale
// around 4. The names Rating1 to Rating5 are neutral because the capture does
// not say what each one measures.
type homeGateTeam struct {
	Talent       float64 // the roster total the step compares with the league's
	TicketPrice  int     // in tenths of a price unit
	BoxPrice     int
	ClubPrice    int
	ParkingPrice int
	Seats        int // every seat in the arena, boxes and club seats included
	Boxes        int
	ClubSeats    int
	ParkingSpots int
	Interest     int // fan interest; more of it raises every sale
	Rating1      int
	Rating2      int
	Rating3      int
	Rating4      int // counted as 8 minus the rating
	Rating5      int // counted as 8 minus the rating, except for parking
	PriceRating  int // how little a price away from the fair one hurts sales
}

// homeGateGame holds the numbers the step takes from outside the team record.
// Three sales read all of them; parking reads only LeagueTalent.
type homeGateGame struct {
	Rating       int // a rating on the same scale as the team's
	LeagueTalent float64
	Wins, Losses int
	SeasonGames  int
	GameFactor   int // a per-game number; the capture does not name it
}

// homeGateSale is one sale's result. Base and Model are the two numbers JSB
// works out before the draw: demand in money at the fair price, then units sold
// at the team's price. Count and Revenue are what it stores.
type homeGateSale struct {
	Base, Model, Price float64
	Count, Revenue     int
}

// homeGateSales holds the four sales in JSB's order.
type homeGateSales struct {
	Tickets, Boxes, Club, Parking homeGateSale
}

// homeGateLine holds the constants of one of the three seat sales. Offsets and
// Scales line up with the factors: team ratings 1 to 5, then the game's rating.
type homeGateLine struct {
	BaseMult     float64
	FairMult     float64
	Offsets      [6]int
	Scales       [6]float64
	InterestLast bool // the fair price takes fan interest after the last rating
}

// JSB's constants for the three seat sales.
var (
	homeGateTickets = homeGateLine{
		BaseMult:     35000000.0 / 41,
		FairMult:     1.92,
		Offsets:      [6]int{21, 11, 31, 41, 51, 61},
		Scales:       [6]float64{1.0 / 25, 1.0 / 15, 1.0 / 35, 1.0 / 45, 1.0 / 55, 1.0 / 65},
		InterestLast: true,
	}
	homeGateBoxes = homeGateLine{
		BaseMult: 297500,
		FairMult: 350,
		Offsets:  [6]int{16, 26, 26, 26, 36, 46},
		Scales:   [6]float64{1.0 / 10, 1.0 / 30, 1.0 / 30, 1.0 / 30, 1.0 / 40, 1.0 / 50},
	}
	homeGateClub = homeGateLine{
		BaseMult: 330000,
		FairMult: 7.5,
		Offsets:  [6]int{16, 16, 36, 26, 36, 46},
		Scales:   [6]float64{1.0 / 20, 1.0 / 20, 1.0 / 40, 1.0 / 30, 1.0 / 40, 1.0 / 50},
	}
)

// jsbTruncate rounds toward zero the way JSB does: to 64 bits first, then it
// keeps the low 32. A number too big for 64 bits, or not a number, gives 0.
// Go's own conversion of those differs between machines.
func jsbTruncate(x float64) int {
	if !(x > -(1<<63) && x < 1<<63) {
		return 0
	}
	return int(int32(int64(x)))
}

// homeGateFactor takes one raw draw and turns it into a factor in [0.9, 1.1).
// Its draw comes from FUN_005c6100 and reads r.Raw(), so a replay logs api
// "raw" under the wrapper label the JSB draw log uses.
func homeGateFactor(r *rng.RNG) float64 {
	u := float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
	return float64(u*0.2) + 0.9
}

// sellAtHomeGate finishes one sale. It cuts demand by how far the price sits
// from the fair price, takes the one draw, caps the units sold at limit, and
// prices them.
func sellAtHomeGate(price, base, fair float64, priceRating, limit int, r *rng.RNG) homeGateSale {
	gap := price / fair
	if gap > 1 {
		gap = fair / price
	}
	// The conversions round each product before the next step, as JSB does. They
	// also stop the compiler from fusing a multiply and an add.
	weight := 1 - float64(float64(priceRating)*0.125)
	keep := 1 - float64(weight*(1-gap))
	s := homeGateSale{Base: base, Price: price, Model: keep * base / price}
	s.Count = min(jsbTruncate(homeGateFactor(r)*s.Model*0.98), limit)
	s.Revenue = jsbTruncate(float64(s.Count) * price)
	return s
}

// homeGateSeats returns the base demand and the fair price of one seat sale.
func homeGateSeats(l homeGateLine, t homeGateTeam, g homeGateGame) (base, fair float64) {
	talent := t.Talent / g.LeagueTalent
	interest := (float64(t.Interest) + 200) * 0.0025
	// The conversion keeps the compiler from fusing this product into the sums
	// below, which it may do across statements.
	full := float64((float64(g.GameFactor) + 8000) * 0.0001 * (interest * talent * l.BaseMult))

	// The team's record moves demand more as the season goes on.
	played := g.Wins + g.Losses
	winShare := 0.5
	if played > 0 {
		winShare = float64(g.Wins) / float64(played)
	}
	swing := float64((winShare+0.5)*full) - full
	base = float64(swing*(float64(played)/float64(g.SeasonGames))) + full

	ratings := [6]int{t.Rating1, t.Rating2, t.Rating3, 8 - t.Rating4, 8 - t.Rating5, g.Rating}
	var f [6]float64
	for i := range f {
		f[i] = float64(ratings[i] + l.Offsets[i])
		base = base * f[i] * l.Scales[i]
	}

	fair = talent * f[0] * l.FairMult
	for i := 1; i < 5; i++ {
		fair = fair * f[i] * l.Scales[i]
	}
	if l.InterestLast {
		return base, fair * f[5] * l.Scales[5] * interest
	}
	return base, fair * interest * f[5] * l.Scales[5]
}

// homeGateParking returns the base demand and the fair price of the parking sale.
func homeGateParking(t homeGateTeam, g homeGateGame) (base, fair float64) {
	talent := t.Talent / g.LeagueTalent
	ratings := float64((t.Rating3+t.Rating1)*6 + 8 - t.Rating4 + t.Rating5 + t.Rating2)
	pull := (float64(ratings*(1.0/15)) + 4) * ((float64(t.Interest) + 500) * (1.0 / 700))
	pull = float64(pull * talent * 0.2)
	base = (pull + 6) * (talent * 26250) * 0.1
	return base, float64(jsbTruncate(pull) + 3)
}

// rollHomeGate ports the four home-gate routines JSB runs on the home team's
// record after a game (parity row pl-0043). In order they sell tickets, boxes,
// club seats and parking. Each takes one draw.
func rollHomeGate(t homeGateTeam, g homeGateGame, r *rng.RNG) homeGateSales {
	var s homeGateSales
	base, fair := homeGateSeats(homeGateTickets, t, g)
	s.Tickets = sellAtHomeGate(float64(t.TicketPrice)*0.1, base, fair, t.PriceRating, t.Seats-20*t.Boxes-t.ClubSeats, r)
	base, fair = homeGateSeats(homeGateBoxes, t, g)
	s.Boxes = sellAtHomeGate(float64(t.BoxPrice), base, fair, t.PriceRating, t.Boxes, r)
	base, fair = homeGateSeats(homeGateClub, t, g)
	s.Club = sellAtHomeGate(float64(t.ClubPrice), base, fair, t.PriceRating, t.ClubSeats, r)
	base, fair = homeGateParking(t, g)
	s.Parking = sellAtHomeGate(float64(t.ParkingPrice), base, fair, t.PriceRating, t.ParkingSpots, r)
	return s
}

// HomeGatePassDraws is the number of draws the home-gate pass takes: one for
// each of the four sales. Only the home team sells.
const HomeGatePassDraws = 4

// HomeGatePass runs rollHomeGate once on r at the end of a replayed game, right
// after PostGamePass. The engine keeps no team money, so it passes a zero record
// and discards the results. The record does not change any draw value. Season.PlayGame
// calls it after every game, in the replay tool and the normal sim alike.
func HomeGatePass(r *rng.RNG) {
	rollHomeGate(homeGateTeam{}, homeGateGame{}, r)
}
