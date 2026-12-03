package paper

import (
	"strings"
	"testing"

	"github.com/Antonio-1110/stocks_but_fr/internal/config"
)

func TestAllocationBuysThenRebalancesOncePerQuarter(t *testing.T) {
	var flat, rising []float64
	for i := 0; i < 80; i++ { // 2026-01-01 on, weekdays: crosses into Q2 at index 64
		flat = append(flat, 50)
		rising = append(rising, 100+float64(i)*2)
	}
	m, b := synthetic(t, map[string][]float64{"0050": rising, "0056": flat}, nil)
	s := allocation{config.Allocation{PaperStage: "build", RebalanceBand: 0.05,
		Buckets: map[string]string{"0050": "growth", "0056": "income"},
		Stages:  map[string]map[string]float64{"build": {"0050": 0.6, "0056": 0.4}}}}

	mi := until(m, 0)
	out, err := s.decide(mi, b, fresh(mi, b))
	must(t, err)
	if got := tickers(out); got != "buy:0050 buy:0056" {
		t.Fatalf("first day: %q, want both bought", got)
	}
	if out[0].Target != b.Cash*0.6 || !strings.Contains(out[1].Reason, "income, 40%") {
		t.Errorf("first buys: %+v %+v", out[0], out[1])
	}
	// Hold 60/40 of 1M from day 0.
	b.pos["0050"] = &position{Ticker: "0050", Opened: m.dates[0], Shares: 6000, Cost: 600_000, Gross: 600_000}
	b.pos["0056"] = &position{Ticker: "0056", Opened: m.dates[0], Shares: 8000, Cost: 400_000, Gross: 400_000}
	b.Cash = 0

	mi = until(m, 30) // same quarter: nothing, however far it drifted
	out, err = s.decide(mi, b, fresh(mi, b))
	must(t, err)
	if len(out) != 0 {
		t.Fatalf("mid-quarter: %q, want nothing", tickers(out))
	}
	mi = until(m, 65) // first run of Q2: 0050 is ~73%, so both are off by more than 5 points
	if q := quarterKey(mi.last()); q != "2026Q2" {
		t.Fatalf("day 65 is in %s, want 2026Q2", q)
	}
	h := fresh(mi, b)
	out, err = s.decide(mi, b, h)
	must(t, err)
	if got := tickers(out); got != "sell:0050 sell:0056 buy:0050 buy:0056" {
		t.Fatalf("new quarter: %q, want both rebalanced", got)
	}
	if !strings.HasPrefix(out[0].Reason, "rebalance: 7") || out[2].Target != h.equity*0.6 {
		t.Errorf("rebalance orders: %+v %+v", out[0], out[2])
	}
	out, err = s.decide(until(m, 66), b, fresh(until(m, 66), b))
	must(t, err)
	if len(out) != 0 {
		t.Errorf("second run of the quarter: %q, want nothing", tickers(out))
	}
}

func TestAllocationSellsFundsDroppedFromTheStage(t *testing.T) {
	m, b := synthetic(t, map[string][]float64{"0050": {100, 100}, "2330": {500, 500}}, nil)
	b.pos["2330"] = &position{Ticker: "2330", Opened: m.dates[0], Shares: 100, Cost: 50_000, Gross: 50_000}
	b.pos["0050"] = &position{Ticker: "0050", Opened: m.dates[0], Shares: 100, Cost: 10_000, Gross: 10_000}
	b.LastRebalance = quarterKey(m.last())
	s := allocation{config.Allocation{PaperStage: "build", RebalanceBand: 0.05,
		Stages: map[string]map[string]float64{"build": {"0050": 1}}}}
	out, err := s.decide(m, b, fresh(m, b))
	must(t, err)
	if got := tickers(out); got != "sell:2330" {
		t.Errorf("got %q, want sell:2330", got)
	}
}
