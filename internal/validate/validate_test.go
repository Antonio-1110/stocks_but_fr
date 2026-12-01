package validate

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/Antonio-1110/stocks_but_fr/internal/config"
	"github.com/Antonio-1110/stocks_but_fr/internal/health"
	"github.com/Antonio-1110/stocks_but_fr/internal/store"
)

func open(t *testing.T) (*store.Store, config.Config) {
	t.Helper()
	cfg := config.Default()
	cfg.Run.DBPath = filepath.Join(t.TempDir(), "radar.db")
	st, err := store.Open(cfg.Run.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { st.Close() })
	exec := func(q string, args ...any) {
		t.Helper()
		if _, err := st.DB.Exec(q, args...); err != nil {
			t.Fatal(err)
		}
	}
	exec(`INSERT INTO companies (market, ticker, name) VALUES ('TW', '2330', 'TSMC'), ('TW', '0050', 'ETF')`)
	for _, d := range []string{"2026-10-07", "2026-10-08"} {
		for _, tk := range []string{"2330", "0050"} {
			exec(`INSERT INTO prices (market, ticker, date, open, high, low, close, adj_close, volume)
				VALUES ('TW', ?, ?, 10, 11, 9, 10, 10, 100)`, tk, d)
		}
	}
	exec(`INSERT INTO monthly_revenue (market, ticker, month, revenue, announced_on)
		VALUES ('TW', '2330', '2026-09-01', 100, '2026-10-10')`)
	return st, cfg
}

var day = time.Date(2026, 10, 9, 0, 0, 0, 0, time.UTC)

func hardFailed(m Manifest) []string {
	var out []string
	for _, c := range m.Hard {
		if !c.OK {
			out = append(out, c.Name)
		}
	}
	return out
}

func TestValidatePassesAndRecordsSnapshot(t *testing.T) {
	st, cfg := open(t)
	m, err := Validate(context.Background(), st.DB, "0050", day, "abc123")
	if err != nil {
		t.Fatalf("err %v, failed %v", err, hardFailed(m))
	}
	if m.Rows["prices"] != 4 || m.Latest["prices"] != "2026-10-08" || m.Latest["revenue_month"] != "2026-09-01" {
		t.Errorf("manifest %+v", m)
	}
	if len(m.Coverage) != 2 || m.Coverage[1].Month != "2026-09" || m.Coverage[1].Have != 1 || m.Coverage[1].Listed != 1 {
		t.Errorf("coverage %+v", m.Coverage)
	}

	if err := Run(context.Background(), cfg, st); err != nil {
		t.Fatal(err)
	}
	var n int
	st.DB.QueryRow(`SELECT COUNT(*) FROM snapshots`).Scan(&n)
	if n != 1 {
		t.Errorf("snapshots = %d, want 1", n)
	}
	body, err := os.ReadFile(filepath.Join(filepath.Dir(cfg.Run.DBPath), "manifest.json"))
	if err != nil {
		t.Fatal(err)
	}
	var got Manifest
	if err := json.Unmarshal(body, &got); err != nil || got.Rows["companies"] != 2 {
		t.Errorf("manifest.json %s (%v)", body, err)
	}
}

func TestValidateBlocksBadData(t *testing.T) {
	// Run checks dates against the clock: pin it to the fixtures' dates, or
	// "future date" stops being in the future once real time passes it.
	now = func() time.Time { return day }
	t.Cleanup(func() { now = time.Now })
	cases := []struct {
		name string
		sql  string
		want string
	}{
		{"zero close", `UPDATE prices SET close = 0 WHERE date = '2026-10-08' AND ticker = '2330'`,
			"price close or adj_close missing or not positive"},
		{"high below low", `UPDATE prices SET high = 8 WHERE date = '2026-10-08' AND ticker = '2330'`,
			"price high below low"},
		{"future date", `INSERT INTO prices (market, ticker, date, open, high, low, close, adj_close)
			VALUES ('TW', '2330', '2026-10-14', 10, 11, 9, 10, 10)`, "price dated in the future"}, // day + 5,
		{"lost prices", `DELETE FROM prices WHERE date = '2026-10-08'`, "prices rows not lost"},
		{"lost revenue", `DELETE FROM monthly_revenue`, "monthly_revenue rows not lost"},
		{"lost margin rows", `DELETE FROM tw_margin`, "tw_margin rows not lost"},
		{"dropped margin table", `DROP TABLE tw_margin`, "tw_margin rows not lost"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			st, cfg := open(t)
			// A newer dataset (#91): counted once it exists.
			if _, err := st.DB.Exec(`CREATE TABLE tw_margin (ticker TEXT, date TEXT);
				INSERT INTO tw_margin VALUES ('2330', '2026-10-07'), ('2330', '2026-10-08')`); err != nil {
				t.Fatal(err)
			}
			if err := Run(context.Background(), cfg, st); err != nil { // previous snapshot
				t.Fatal(err)
			}
			if _, err := st.DB.Exec(tc.sql); err != nil {
				t.Fatal(err)
			}
			m, err := Validate(context.Background(), st.DB, "0050", day.Add(time.Hour), "")
			if !errors.Is(err, ErrFailed) {
				t.Fatalf("err = %v, want ErrFailed", err)
			}
			found := false
			for _, name := range hardFailed(m) {
				found = found || name == tc.want
			}
			if !found {
				t.Errorf("failed %v, want %q among them", hardFailed(m), tc.want)
			}
			// Nothing is stored for a failed snapshot.
			if err := Run(context.Background(), cfg, st); !errors.Is(err, ErrFailed) {
				t.Errorf("Run err = %v, want ErrFailed", err)
			}
			var n int
			st.DB.QueryRow(`SELECT COUNT(*) FROM snapshots`).Scan(&n)
			if n != 1 {
				t.Errorf("snapshots = %d, want only the first", n)
			}
		})
	}
}

// Soft checks are reported but never block.
func TestSoftChecksDoNotBlock(t *testing.T) {
	st, _ := open(t)
	st.DB.Exec(`UPDATE prices SET open = 20 WHERE ticker = '2330'`)
	st.DB.Exec(`UPDATE prices SET open = 0 WHERE ticker = '0050'`) // stored "no open" (#57) isn't counted
	st.DB.Exec(`INSERT INTO companies (market, ticker, name) VALUES ('TW', '1101', 'No revenue')`)
	m, err := Validate(context.Background(), st.DB, "0050", day, "")
	if err != nil {
		t.Fatal(err)
	}
	counts := map[string]int64{}
	for _, c := range m.Soft {
		counts[c.Name] = c.Count
	}
	if counts["open outside the day's low-high range"] != 2 || counts["listed stocks with no revenue"] != 1 {
		t.Errorf("soft checks %+v", m.Soft)
	}

	// A newest day only partly collected is reported (#60).
	st.DB.Exec(`DELETE FROM prices WHERE ticker = '2330' AND date = '2026-10-08'`)
	m, err = Validate(context.Background(), st.DB, "0050", day, "")
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range m.Soft {
		if c.Name == "newest price day fully collected" && (c.OK || c.Count != 1) {
			t.Errorf("partial day check %+v", c)
		}
	}
}

func TestHealthPage(t *testing.T) {
	// Run checks revenue months against the clock: pin it to the fixtures'
	// dates, or the test fails once real time moves past them (#79).
	now = func() time.Time { return day }
	t.Cleanup(func() { now = time.Now })
	st, cfg := open(t)
	dir := t.TempDir()
	// Before any snapshot the page still renders.
	if err := renderHealth(st.DB, cfg, dir, day); err != nil {
		t.Fatal(err)
	}
	body, _ := os.ReadFile(filepath.Join(dir, "health.html"))
	if !strings.Contains(string(body), "No snapshot yet") {
		t.Errorf("empty page: %s", body)
	}
	if err := Run(context.Background(), cfg, st); err != nil {
		t.Fatal(err)
	}
	if err := renderHealth(st.DB, cfg, dir, day); err != nil {
		t.Fatal(err)
	}
	body, _ = os.ReadFile(filepath.Join(dir, "health.html"))
	for _, want := range []string{"all pass", "Revenue 2026-09", "100%", "listed stocks with no revenue", "Recent snapshots"} {
		if !strings.Contains(string(body), want) {
			t.Errorf("page lacks %q", want)
		}
	}
}

// Issue #90: the Sources strip lists failed collect steps first, with their
// streak, from source_runs.
func TestHealthPageSources(t *testing.T) {
	st, cfg := open(t)
	dir := t.TempDir()
	r1 := time.Date(2026, 10, 1, 22, 0, 0, 0, time.UTC)
	r2 := r1.Add(24 * time.Hour)
	for _, r := range []time.Time{r1, r2} {
		if err := health.Record(st.DB, r, "tw-prices", r, nil); err != nil {
			t.Fatal(err)
		}
		if err := health.Record(st.DB, r, "tw-margin", r, errors.New("HTTP 403")); err != nil {
			t.Fatal(err)
		}
	}
	if err := renderHealth(st.DB, cfg, dir, day); err != nil {
		t.Fatal(err)
	}
	b, _ := os.ReadFile(filepath.Join(dir, "health.html"))
	body := string(b)
	for _, want := range []string{"1 failing", "<b>tw-margin</b>", "failed 2× in a row", "last ok never", "HTTP 403", "<b>tw-prices</b>", "Data tables"} {
		if !strings.Contains(body, want) {
			t.Errorf("page lacks %q", want)
		}
	}
	if strings.Index(body, "<b>tw-margin</b>") > strings.Index(body, "<b>tw-prices</b>") {
		t.Error("failed steps should come first")
	}
}
