package allocation

import (
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/Antonio-1110/stocks_but_fr/internal/config"
	"github.com/Antonio-1110/stocks_but_fr/internal/store"
)

func TestBuildAndRender(t *testing.T) {
	dir := t.TempDir()
	st, err := store.Open(filepath.Join(dir, "radar.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()
	db := st.DB
	exec := func(q string, args ...any) {
		t.Helper()
		if _, err := db.Exec(q, args...); err != nil {
			t.Fatal(err)
		}
	}
	exec(`CREATE TABLE IF NOT EXISTS tw_adj_events (ticker TEXT, date TEXT, kind TEXT, ratio REAL, PRIMARY KEY (ticker, date, kind))`)
	exec(`INSERT INTO companies (market, ticker, name) VALUES ('TW', 'GROW', 'Growth fund'), ('TW', 'PAY', 'Payer')`)
	// Two years of prices; PAY pays 2% every March and September, GROW nothing.
	for d := time.Date(2024, 12, 1, 0, 0, 0, 0, time.UTC); !d.After(time.Date(2026, 11, 30, 0, 0, 0, 0, time.UTC)); d = d.AddDate(0, 0, 7) {
		for _, tk := range []string{"GROW", "PAY"} {
			exec(`INSERT INTO prices (market, ticker, date, close, adj_close) VALUES ('TW', ?, ?, 10, 10)`, tk, d.Format("2006-01-02"))
		}
	}
	for _, d := range []string{"2025-03-17", "2025-09-15", "2026-03-16", "2026-09-14"} {
		exec(`INSERT INTO tw_adj_events VALUES ('PAY', ?, 'dividend', 0.98)`, d)
	}
	exec(`INSERT INTO tw_adj_events VALUES ('GROW', '2026-05-01', 'split', 0.25)`) // not a payout

	a := config.Allocation{PaperStage: "build", YieldYears: 5, WithdrawRate: 0.04, ExpectedReturn: 0.07, BridgeAt: 0.5,
		Buckets: map[string]string{"GROW": "growth", "PAY": "income"},
		Stages: map[string]map[string]float64{
			"build":  {"GROW": 0.75, "PAY": 0.25},
			"income": {"GROW": 0.25, "PAY": 0.75},
		}}
	if err := a.Validate(); err != nil {
		t.Fatal(err)
	}
	p, err := Build(db, a)
	if err != nil {
		t.Fatal(err)
	}
	if len(p.Funds) != 2 || p.Funds[0].Ticker != "GROW" || p.Funds[1].Ticker != "PAY" {
		t.Fatalf("funds = %+v", p.Funds)
	}
	pay := p.Funds[1]
	// 8% over ~2 years of history = ~4% a year.
	if math.Abs(pay.PlanYield-0.08/pay.Years) > 1e-9 || pay.Years < 1.9 || pay.Years > 2 {
		t.Errorf("PAY planning yield %.4f over %.2f years", pay.PlanYield, pay.Years)
	}
	if math.Abs(pay.Last12-0.04) > 1e-9 || !pay.Pays[2] || !pay.Pays[8] || pay.Pays[0] {
		t.Errorf("PAY last 12 = %.4f, pays = %v", pay.Last12, pay.Pays)
	}
	if p.Funds[0].PlanYield != 0 {
		t.Errorf("a split counted as a payout: %v", p.Funds[0].PlanYield)
	}
	if len(p.Stages) != 2 || p.Stages[0].ID != "build" || !p.Stages[0].Paper || p.Stages[1].ID != "income" {
		t.Fatalf("stages = %+v", p.Stages)
	}
	march := p.Stages[1].Month[2] // income stage: 75% in PAY, 2% a year in March per 1M
	if want := 0.75 * 0.04 / pay.Years * 1_000_000; math.Abs(march-want) > 1e-6 {
		t.Errorf("income stage March = %.0f, want %.0f", march, want)
	}

	out := filepath.Join(dir, "public")
	if err := write(p, out, time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)); err != nil {
		t.Fatal(err)
	}
	html, err := os.ReadFile(filepath.Join(out, "allocation.html"))
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{`"id":"income"`, "Payer", `data-cal="build"`, "Cash a year per 1M"} {
		if !strings.Contains(string(html), want) {
			t.Errorf("page lacks %q", want)
		}
	}
}

func TestValidateRejectsBadWeights(t *testing.T) {
	a := config.Allocation{PaperStage: "build", Stages: map[string]map[string]float64{"build": {"A": 0.5, "B": 0.4}}}
	if err := a.Validate(); err == nil {
		t.Error("weights summing to 0.9 passed")
	}
	a.Stages["build"]["B"] = 0.5
	a.PaperStage = "nope"
	if err := a.Validate(); err == nil {
		t.Error("unknown paper stage passed")
	}
}
