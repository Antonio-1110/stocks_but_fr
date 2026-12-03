package paper

import (
	"fmt"
	"math"
	"sort"

	"github.com/Antonio-1110/stocks_but_fr/internal/config"
)

// --- allocation (issue #103) ----------------------------------------------------

// allocation holds [allocation]'s paper_stage at fixed weights. It buys every
// fund on its first day (and any target fund it doesn't hold yet, e.g. after a
// skipped buy). Once a quarter, on the first run in a new quarter, any holding
// more than rebalance_band from its target weight is sold and bought back at
// its target the next open. The engine trades whole positions, so a rebalance
// pays a full round trip on each drifted fund; the band keeps that rare.
// Distributions are reinvested (adjusted shares), as in the other portfolios.
// The quarter last checked is kept in the book's LastRebalance ("2026Q4").
type allocation struct {
	p config.Allocation
}

func quarterKey(day string) string {
	var y, m int
	fmt.Sscanf(day, "%d-%d", &y, &m)
	return fmt.Sprintf("%dQ%d", y, (m-1)/3+1)
}

func (s allocation) decide(m *market, b *book, h holdings) ([]*order, error) {
	w := s.p.Stages[s.p.PaperStage]
	if len(w) == 0 {
		return nil, fmt.Errorf("[allocation] paper_stage %q has no weights", s.p.PaperStage)
	}
	day := m.last()
	tickers := make([]string, 0, len(w))
	for t := range w {
		tickers = append(tickers, t)
	}
	sort.Slice(tickers, func(i, j int) bool {
		if w[tickers[i]] != w[tickers[j]] {
			return w[tickers[i]] > w[tickers[j]]
		}
		return tickers[i] < tickers[j]
	})
	pending := map[string]bool{}
	for _, o := range b.orders {
		if o.Status == "pending" {
			pending[o.Ticker] = true
		}
	}

	var out []*order
	// Anything held that the stage no longer names goes.
	for _, t := range sortedKeys(b.pos) {
		if _, ok := w[t]; !ok && !h.leave[t] {
			out = append(out, &order{Ticker: t, Side: "sell", Reason: "not in the " + s.p.PaperStage + " stage any more"})
		}
	}

	rebalance := map[string]string{}
	if q := quarterKey(day); b.LastRebalance != q && len(b.pos) > 0 {
		b.LastRebalance = q
		for _, t := range tickers {
			if b.pos[t] == nil || h.leave[t] || pending[t] {
				continue
			}
			got := h.value[t] / h.equity
			if math.Abs(got-w[t]) > s.p.RebalanceBand {
				rebalance[t] = fmt.Sprintf("rebalance: %.1f%% of the portfolio, target %.0f%%", got*100, w[t]*100)
			}
		}
	} else if b.LastRebalance == "" {
		b.LastRebalance = quarterKey(day)
	}
	for _, t := range tickers {
		if why, ok := rebalance[t]; ok {
			out = append(out, &order{Ticker: t, Side: "sell", Reason: why})
		}
	}
	for _, t := range tickers {
		if _, ok := m.on(t, day); !ok {
			continue // not trading today; try again tomorrow
		}
		why, re := rebalance[t]
		if !re && (b.pos[t] != nil || pending[t]) {
			continue
		}
		if !re {
			why = fmt.Sprintf("%s stage: %s, %.0f%% of the portfolio", s.p.PaperStage, s.p.Buckets[t], w[t]*100)
		}
		out = append(out, &order{Ticker: t, Side: "buy", Target: h.equity * w[t], Reason: why})
	}
	return out, nil
}
