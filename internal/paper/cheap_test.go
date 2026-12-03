package paper

import (
	"math"
	"strings"
	"testing"

	"github.com/Antonio-1110/stocks_but_fr/internal/config"
	"github.com/Antonio-1110/stocks_but_fr/internal/market/tw/valuation"
)

func TestCheapMomentumRanksCheapStocksAtHighs(t *testing.T) {
	var rising, falling []float64
	for i := 0; i < 40; i++ {
		rising = append(rising, 100*math.Pow(1.002, float64(i)))
		falling = append(falling, 200-2*float64(i))
	}
	drop := append([]float64{}, rising[:34]...)
	drop = append(drop, rising[33]*0.8, rising[33]*0.8)
	m, b := synthetic(t, map[string][]float64{"2001": drop, "2002": rising, "2003": falling, "2004": rising}, nil)
	_, err := m.db.Exec(valuation.Valuations.Schema)
	must(t, err)
	// 2001 is cheap, 2002 dear, 2003 cheapest but far below its high, 2004 has no valuation.
	for _, d := range m.dates {
		for tk, v := range map[string][2]float64{"2001": {8, 0.9}, "2002": {40, 5}, "2003": {4, 0.4}} {
			_, err := m.db.Exec(`INSERT INTO tw_valuations (market, ticker, date, per, pbr) VALUES ('TW', ?, ?, ?, ?)`,
				tk, d, v[0], v[1])
			must(t, err)
		}
	}
	s := cheapMomentum{config.CheapMomentum{MaxPositions: 1, ExitRank: 1, RebalanceDays: 5, HighDays: 20,
		MaxBelowHigh: 0.1, CheapWeight: 0.5, MinADVNTD: 1e6, ADVDays: 5, MinPrice: 10, StopLoss: 0.15}, m.db}
	mi := until(m, 30)
	ranks, err := s.ranking(mi, mi.last())
	must(t, err)
	if len(ranks) != 2 || ranks[0].t != "2001" || ranks[1].t != "2002" {
		t.Fatalf("ranking = %v, want 2001 then 2002", ranks)
	}
	out, err := s.decide(mi, b, fresh(mi, b))
	must(t, err)
	if got := tickers(out); got != "buy:2001" || !strings.Contains(out[0].Reason, "cheap") {
		t.Fatalf("first ranking: %q, want buy:2001", got)
	}
	b.pos["2001"] = &position{Ticker: "2001", Opened: m.dates[31], Shares: 1000, Cost: 100_000, Gross: 100_000}
	mi = until(m, 34)
	out, err = s.decide(mi, b, fresh(mi, b))
	must(t, err)
	if got := tickers(out); got != "sell:2001" || !strings.Contains(out[0].Reason, "trailing stop") {
		t.Errorf("after a 20%% drop: %q, want the trailing stop", got)
	}
}

func TestValuationsWithoutTheTable(t *testing.T) {
	m, _ := synthetic(t, map[string][]float64{"2001": {100}}, nil)
	v, err := valuations(m.db, m, m.last())
	if err != nil || len(v) != 0 {
		t.Errorf("valuations = %v, %v; want none and no error", v, err)
	}
}
