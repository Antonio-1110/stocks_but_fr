// Package allocation renders allocation.html (issue #103): the [allocation]
// stages of radar.toml as bucket weights, each fund's planning yield and payout
// months, the cash each stage pays per month per 1M NTD, and an in-browser
// calculator from a starting amount and monthly saving to a monthly income goal.
//
// Payouts come from stored prices and dividend adjustment events: on an
// ex-dividend day, ratio = 1 - cash / previous close, so 1 - ratio is that
// payout's yield. Nothing personal is read or written: the page is public and
// the calculator's inputs stay in the viewer's browser.
package allocation

import (
	"context"
	"database/sql"
	"fmt"
	"sort"
	"time"

	"github.com/Antonio-1110/stocks_but_fr/internal/config"
	"github.com/Antonio-1110/stocks_but_fr/internal/store"
)

// Buckets in display order.
var Buckets = []Bucket{
	{"growth", "Growth", "Broad stock index funds: most of the long-run return, little cash."},
	{"income", "High dividend", "Taiwan high-dividend ETFs, staggered so one of them pays every month."},
	{"bonds", "Bonds", "Long US corporate bonds in NTD: monthly cash, and they often rise when stocks fall."},
}

type Bucket struct{ ID, Label, Blurb string }

var stageText = map[string]struct{ label, blurb string }{
	"build":  {"Build", "Now: let the money compound. Payouts are reinvested."},
	"bridge": {"Bridge", "Halfway to the goal: more payers and bonds, smaller drops."},
	"income": {"Income", "At the goal: live on the payouts, keep some growth so income keeps up with prices."},
}

// Fund is one ETF named in [allocation.buckets].
type Fund struct {
	Ticker, Name, Bucket string
	Close                float64
	PriceDate            string
	Listed               string
	PlanYield            float64     // average yearly payout yield over yield_years (or since listing)
	Last12               float64     // payout yield over the last 12 months
	MonthYield           [12]float64 // average payout yield by calendar month, same window as PlanYield
	Pays                 [12]bool    // paid in that calendar month in the last two years
	Years                float64     // length of the PlanYield window
}

// Stage is one [allocation.stages] mix.
type Stage struct {
	ID, Label, Blurb string
	Paper            bool
	Holdings         []Holding
	Buckets          []Share
	Yield            float64     // weighted planning yield
	Month            [12]float64 // NTD per 1M NTD, by calendar month
}

type Holding struct {
	Fund   *Fund
	Weight float64
	Month  [12]float64 // NTD per 1M NTD of the whole portfolio
}

type Share struct {
	Bucket Bucket
	Weight float64
}

// Plan is everything the page shows.
type Plan struct {
	AsOf   string
	Funds  []*Fund
	Stages []Stage
	Cfg    config.Allocation
}

// Render is the `radar render` step.
func Render(_ context.Context, cfg config.Config, st *store.Store) error {
	if err := cfg.Allocation.Validate(); err != nil {
		return err
	}
	p, err := Build(st.DB, cfg.Allocation)
	if err != nil {
		return err
	}
	return write(p, cfg.Run.PublicDir, time.Now())
}

// Build reads prices and payouts for every fund the stages name.
func Build(db *sql.DB, a config.Allocation) (*Plan, error) {
	p := &Plan{Cfg: a}
	byTicker := map[string]*Fund{}
	var tickers []string
	for _, st := range a.Stages {
		for t := range st {
			if byTicker[t] == nil {
				byTicker[t] = &Fund{Ticker: t, Bucket: a.Buckets[t]}
				tickers = append(tickers, t)
			}
		}
	}
	sort.Slice(tickers, func(i, j int) bool {
		bi, bj := bucketIndex(byTicker[tickers[i]].Bucket), bucketIndex(byTicker[tickers[j]].Bucket)
		if bi != bj {
			return bi < bj
		}
		return tickers[i] < tickers[j]
	})
	for _, t := range tickers {
		f := byTicker[t]
		if err := fund(db, f, a.YieldYears); err != nil {
			return nil, fmt.Errorf("allocation: %s: %w", t, err)
		}
		if f.PriceDate > p.AsOf {
			p.AsOf = f.PriceDate
		}
		p.Funds = append(p.Funds, f)
	}
	for _, id := range a.StageOrder() {
		w := a.Stages[id]
		txt := stageText[id]
		if txt.label == "" {
			txt.label = id
		}
		s := Stage{ID: id, Label: txt.label, Blurb: txt.blurb, Paper: id == a.PaperStage}
		share := map[string]float64{}
		for _, f := range p.Funds {
			x, ok := w[f.Ticker]
			if !ok {
				continue
			}
			h := Holding{Fund: f, Weight: x}
			for m := range 12 {
				h.Month[m] = x * f.MonthYield[m] * 1_000_000
				s.Month[m] += h.Month[m]
			}
			s.Yield += x * f.PlanYield
			share[f.Bucket] += x
			s.Holdings = append(s.Holdings, h)
		}
		for _, b := range Buckets {
			if share[b.ID] > 0 {
				s.Buckets = append(s.Buckets, Share{b, share[b.ID]})
			}
		}
		p.Stages = append(p.Stages, s)
	}
	return p, nil
}

func bucketIndex(id string) int {
	for i, b := range Buckets {
		if b.ID == id {
			return i
		}
	}
	return len(Buckets)
}

func fund(db *sql.DB, f *Fund, yieldYears int) error {
	err := db.QueryRow(`SELECT name FROM companies WHERE market = 'TW' AND ticker = ?`, f.Ticker).Scan(&f.Name)
	if err != nil && err != sql.ErrNoRows {
		return err
	}
	var first sql.NullString
	if err := db.QueryRow(`SELECT MIN(date), MAX(date) FROM prices WHERE market = 'TW' AND ticker = ? AND close > 0`,
		f.Ticker).Scan(&first, new(sql.NullString)); err != nil {
		return err
	}
	if !first.Valid {
		return nil // no prices yet: the page shows it without numbers
	}
	f.Listed = first.String
	if err := db.QueryRow(`SELECT date, close FROM prices WHERE market = 'TW' AND ticker = ? AND close > 0
		ORDER BY date DESC LIMIT 1`, f.Ticker).Scan(&f.PriceDate, &f.Close); err != nil {
		return err
	}
	end, _ := time.Parse("2006-01-02", f.PriceDate)
	listed, _ := time.Parse("2006-01-02", f.Listed)
	from := end.AddDate(-yieldYears, 0, 0)
	if listed.After(from) {
		from = listed
	}
	f.Years = end.Sub(from).Hours() / 24 / 365.25
	rows, err := db.Query(`SELECT date, ratio FROM tw_adj_events
		WHERE ticker = ? AND kind = 'dividend' AND ratio > 0 AND ratio < 1 AND date > ? AND date <= ?`,
		f.Ticker, end.AddDate(-yieldYears, 0, 0).Format("2006-01-02"), f.PriceDate)
	if err != nil {
		return err
	}
	defer rows.Close()
	var sum [12]float64
	yearAgo := end.AddDate(-1, 0, 0).Format("2006-01-02")
	twoAgo := end.AddDate(-2, 0, 0).Format("2006-01-02")
	for rows.Next() {
		var d string
		var ratio float64
		if err := rows.Scan(&d, &ratio); err != nil {
			return err
		}
		day, err := time.Parse("2006-01-02", d)
		if err != nil {
			continue
		}
		y := 1 - ratio
		sum[day.Month()-1] += y
		if d > yearAgo {
			f.Last12 += y
		}
		if d > twoAgo {
			f.Pays[day.Month()-1] = true
		}
	}
	if err := rows.Err(); err != nil {
		return err
	}
	span := f.Years
	if span < 1 { // under a year of history: its payouts so far stand for a year
		span = 1
	}
	for m := range 12 {
		f.MonthYield[m] = sum[m] / span
		f.PlanYield += f.MonthYield[m]
	}
	return nil
}
