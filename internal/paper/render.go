package paper

import (
	"context"
	"database/sql"
	"embed"
	"encoding/json"
	"fmt"
	"html/template"
	"math"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/Antonio-1110/stocks_but_fr/internal/config"
	"github.com/Antonio-1110/stocks_but_fr/internal/store"
)

//go:embed templates/paper.html
var templates embed.FS

// ordersShown caps the trade list per portfolio; pending orders always show.
const ordersShown = 60

type Page struct {
	Title       string
	GeneratedAt string
	PriceDate   string
	Portfolios  []View
	Costs       config.TWCosts
	Benchmark   string
	// Current is set on a strategy's own page (paper-<name>.html); nil on
	// paper.html, the scoreboard.
	Current *View
}

// PageFile is the file a portfolio's own page is written to.
func PageFile(name string) string { return "paper-" + name + ".html" }

// View is one portfolio as the page shows it.
type View struct {
	Name, Title, Rules string
	StartedOn          string
	Capital            float64
	Value              float64 // liquidation value at the last close
	Return             float64
	Bench              float64 // benchmark liquidation value; 0 before it is bought
	BenchReturn        float64
	HasBench           bool
	Cash               float64
	Fees, Tax          float64
	Holdings           []Holding
	Orders             []OrderRow
	Chart              Chart
	Last30             Compare // against the benchmark over the last 30 days (issue #75)
	Today              Day     // change on the latest trading day (issue #87)
	NewOrders          int     // orders filled on the latest trading day
}

// Day is a portfolio's and its benchmark's change from the previous trading
// day's mark to the latest close (issue #87). OK is false on the first day.
type Day struct {
	OK          bool
	Date        string // the latest trading day
	Return      float64
	Money       float64 // NTD gained or lost
	HasBench    bool
	BenchReturn float64
}

type Holding struct {
	Ticker, Name, Link string
	Opened             string
	Cost, Value        float64
	Return             float64 // after the costs of selling now
	Weight             float64
	Day                float64 // close-to-close change today, dividends included
	HasDay             bool    // false for a stock bought today (Return covers it) or without a bar today
	New                bool    // bought on the latest trading day
}

type OrderRow struct {
	Ticker, Name, Link   string
	Side, Reason, Status string
	SignalDate, FillDate string
	Price, Value         float64
	Costs                float64
	PnL                  float64
	HasPnL               bool
	Note                 string
	New                  bool // filled on the latest trading day
}

// Chart is the equity curve: return since start, portfolio vs benchmark.
type Chart struct {
	Points          int
	Path, BenchPath string
	Ticks           []Tick
	ZeroY           float64
	First, Last     string
	EndY, BenchEndY float64
	EndLabel        string
	BenchEndLabel   string
	Data            string // JSON for the hover readout
}

type Tick struct {
	Y     float64
	Label string
}

var titles = map[string]struct{ title, rules string }{
	"revenue_momentum": {"Revenue momentum",
		"Monthly, the day after revenue is due: hold the top names with strong revenue YoY 3 months running and a price near its 52-week high. Stop loss between rebalances."},
	"revenue_momentum_foreign": {"Revenue momentum + 外資",
		"Revenue momentum, with foreign investors' net buying over the last 60 trading days (as a share of traded value) as a third of the ranking score."},
	"cycle_bottom": {"Cycle bottom",
		"Daily: buy cyclicals (semis, panels, shipping, steel, plastics) when revenue YoY turns up after a long negative stretch; sell when it rolls over or on the stop loss."},
	"record_revenue": {"Record revenue trades",
		"Monthly, the day after revenue is due: buy up to 8 stocks whose revenue just hit a 3-year high with YoY of 20% or more. Sell after 20 trading days unless they post another record, or 10% below their high since bought."},
	"breakout": {"Breakout swing",
		"Daily, while 0050 is above its 200-day average: buy up to 8 stocks closing at a new 55-day high on at least twice their usual traded value. Sell on a trailing stop 3 average daily moves below the high since bought."},
	"window_dressing": {"投信 window dressing",
		"Four weeks before each quarter end: buy the 10 small and mid caps 投信 bought hardest over 20 days (as a share of traded value). Sell everything 3 days before the quarter ends, or on a 10% stop."},
	"pullback": {"Pullback buys",
		"Daily: among strong stocks (top 20% by 120-day return, above their 200-day average), buy up to 10 whose 2-day RSI drops below 5. Sell back above the 5-day average, after 10 days, or on a 10% stop. Trades a lot: fees and tax weigh heavily."},
	"narrative": {"World narratives",
		"Daily: hold the Taiwan winners of narratives (Fed, tariffs, AI, leadership changes...) where our view differs from the prediction market's odds by 8+ points, sized by the gap, or, with no view, where the odds jumped 10+ points in 5 days. Sell when the narrative goes quiet or 15% below cost."},
	"near_high": {"52-week high + revenue",
		"Weekly: rank liquid stocks by closeness to their 52-week high and latest revenue YoY (half each), hold the top 10 and keep a holding while it ranks in the top 30. Sell between rankings 10% below the high since bought."},
	"cheap_momentum": {"Cheap + 52-week high",
		"Weekly: among liquid stocks within 10% of their 52-week high, rank by closeness to the high and cheapness (low P/E and P/B), half each; hold the top 10 and keep a holding while it ranks in the top 30. Sell between rankings 15% below the high since bought."},
	"allocation": {"Allocation (build stage)",
		"Not a trading strategy: the build stage of the allocation plan (growth, high-dividend and bond ETFs at fixed weights, see the Allocation page). Once a quarter, a fund more than 5 points off its target is sold and bought back at target. Distributions are reinvested."},
}

// Render is the `radar render` step: paper.html next to the dashboard.
func Render(_ context.Context, cfg config.Config, st *store.Store) error {
	return render(st.DB, cfg, cfg.Run.PublicDir, time.Now())
}

func render(db *sql.DB, cfg config.Config, dir string, now time.Time) error {
	if err := migrate(db); err != nil {
		return err
	}
	page := Page{
		Title:       "Paper portfolios",
		GeneratedAt: now.In(taipei).Format("2006-01-02 15:04") + " (台北)",
		Costs:       cfg.Costs.TW,
		Benchmark:   cfg.Paper.Benchmark,
	}
	m, err := loadMarket(db, 5, "", cfg.Paper.MinCoverage)
	if err != nil {
		return err
	}
	if len(m.dates) > 0 {
		page.PriceDate = m.last()
	}
	for _, name := range cfg.Paper.Strategies {
		b, err := load(db, name)
		if err != nil {
			return err
		}
		if b == nil || len(m.dates) == 0 {
			continue
		}
		v, err := view(db, m, b, cfg.Costs.TW)
		if err != nil {
			return err
		}
		page.Portfolios = append(page.Portfolios, v)
	}

	tmpl, err := template.New("paper.html").Funcs(funcs).ParseFS(templates, "templates/paper.html")
	if err != nil {
		return err
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	if err := write(tmpl, dir, "paper.html", page); err != nil {
		return err
	}
	for i := range page.Portfolios {
		p := page
		p.Current = &page.Portfolios[i]
		p.Title = p.Current.Title
		if err := write(tmpl, dir, PageFile(p.Current.Name), p); err != nil {
			return err
		}
	}
	return nil
}

// write writes to a temp file and renames, so a failed render never leaves a
// half page.
func write(tmpl *template.Template, dir, name string, page Page) error {
	tmp := filepath.Join(dir, "."+name+".tmp")
	f, err := os.Create(tmp)
	if err != nil {
		return err
	}
	if err := tmpl.Execute(f, page); err != nil {
		f.Close()
		os.Remove(tmp)
		return err
	}
	if err := f.Close(); err != nil {
		return err
	}
	return os.Rename(tmp, filepath.Join(dir, name))
}

func view(db *sql.DB, m *market, b *book, costs config.TWCosts) (View, error) {
	t := titles[b.Name]
	if t.title == "" {
		t.title = b.Name
	}
	v := View{Name: b.Name, Title: t.title, Rules: t.rules, StartedOn: b.StartedOn,
		Capital: b.Capital, Cash: b.Cash}
	e := equityRow(m, b, costs)
	v.Value = e.liquidation
	v.Return = e.liquidation/b.Capital - 1
	if e.bench.Valid {
		v.HasBench, v.Bench = true, e.bench.Float64
		v.BenchReturn = e.bench.Float64/b.Capital - 1
	}
	pos, err := loadPositions(db, b.Name)
	if err != nil {
		return View{}, err
	}
	for _, p := range pos {
		val := worth(m, p.Ticker, p.Opened, p.Shares, m.last())
		net := val - costs.Commission(val) - sellTax(costs, p.Ticker, val)
		h := Holding{Ticker: p.Ticker, Name: m.names[p.Ticker], Link: goodinfo(p.Ticker),
			Opened: p.Opened, Cost: p.Cost, Value: val, Return: net/p.Cost - 1}
		if e.holdings+e.cash > 0 {
			h.Weight = val / (e.holdings + e.cash)
		}
		h.Day, h.HasDay = dayChange(m, p.Ticker, p.Opened)
		h.New = p.Opened >= m.last()
		v.Holdings = append(v.Holdings, h)
	}

	if err := db.QueryRow(`SELECT COALESCE(SUM(commission), 0), COALESCE(SUM(tax), 0) FROM paper_orders
		WHERE portfolio = ? AND status = 'filled'`, b.Name).Scan(&v.Fees, &v.Tax); err != nil {
		return View{}, err
	}
	pending, err := loadOrders(db, b.Name, `status = 'pending'`, 0)
	if err != nil {
		return View{}, err
	}
	done, err := loadOrders(db, b.Name, `status != 'pending'`, ordersShown)
	if err != nil {
		return View{}, err
	}
	for _, o := range append(pending, done...) {
		r := OrderRow{Ticker: o.Ticker, Name: m.names[o.Ticker], Link: goodinfo(o.Ticker),
			Side: o.Side, Reason: o.Reason, Status: o.Status, SignalDate: o.SignalDate,
			FillDate: o.FillDate, Price: o.Price, Value: o.Value, Costs: o.Commission + o.Tax, Note: o.Note}
		if o.Status == "pending" && o.Side == "buy" {
			r.Value = o.Target
		}
		if o.Side == "sell" && o.Status == "filled" {
			r.PnL, r.HasPnL = o.PnL, true
		}
		r.New = o.Status == "filled" && o.FillDate == m.last()
		if r.New {
			v.NewOrders++
		}
		v.Orders = append(v.Orders, r)
	}

	if v.Last30, err = last30(db, b.Name); err != nil {
		return View{}, err
	}
	if v.Today, err = today(db, b.Name, m.last(), v.Value, v.Bench, v.HasBench); err != nil {
		return View{}, err
	}
	v.Chart, err = chart(db, b)
	return v, err
}

// dayChange is a held stock's close-to-close change on the latest trading
// day, on the adjusted scale so an ex-dividend day isn't a fake drop. A stock
// bought that day has none: its return since the fill says it all.
func dayChange(m *market, ticker, opened string) (float64, bool) {
	d := m.last()
	if opened >= d {
		return 0, false
	}
	cur, ok := m.on(ticker, d)
	if !ok {
		return 0, false
	}
	prev, ok := m.before(ticker, d)
	if !ok || prev.adj <= 0 || cur.adj <= 0 {
		return 0, false
	}
	return cur.adj/prev.adj - 1, true
}

// today compares the latest values with the newest stored mark before the
// latest trading day (issue #87).
func today(db *sql.DB, name, last string, value, bench float64, hasBench bool) (Day, error) {
	var date string
	var liq float64
	var pb sql.NullFloat64
	err := db.QueryRow(`SELECT date, liquidation, bench FROM paper_equity
		WHERE portfolio = ? AND date < ? ORDER BY date DESC LIMIT 1`, name, last).Scan(&date, &liq, &pb)
	if err == sql.ErrNoRows || (err == nil && liq <= 0) {
		return Day{}, nil
	}
	if err != nil {
		return Day{}, err
	}
	d := Day{OK: true, Date: last, Return: value/liq - 1, Money: value - liq}
	if hasBench && pb.Valid && pb.Float64 > 0 {
		d.HasBench, d.BenchReturn = true, bench/pb.Float64-1
	}
	return d, nil
}

func goodinfo(t string) string { return "https://goodinfo.tw/tw/StockDetail.asp?STOCK_ID=" + t }

// Chart geometry, in SVG user units.
const (
	chartW, chartH = 640.0, 220.0
	padL, padR     = 46.0, 64.0
	padT, padB     = 10.0, 22.0
)

func chart(db *sql.DB, b *book) (Chart, error) {
	q, err := db.Query(`SELECT date, liquidation, bench FROM paper_equity WHERE portfolio = ? ORDER BY date`, b.Name)
	if err != nil {
		return Chart{}, err
	}
	defer q.Close()
	type pt struct {
		Date string   `json:"d"`
		P    float64  `json:"p"`
		B    *float64 `json:"b,omitempty"`
	}
	var pts []pt
	for q.Next() {
		var d string
		var liq float64
		var bench sql.NullFloat64
		if err := q.Scan(&d, &liq, &bench); err != nil {
			return Chart{}, err
		}
		p := pt{Date: d, P: liq/b.Capital - 1}
		if bench.Valid {
			x := bench.Float64/b.Capital - 1
			p.B = &x
		}
		pts = append(pts, p)
	}
	if err := q.Err(); err != nil || len(pts) == 0 {
		return Chart{}, err
	}

	lo, hi := 0.0, 0.0
	for _, p := range pts {
		lo, hi = math.Min(lo, p.P), math.Max(hi, p.P)
		if p.B != nil {
			lo, hi = math.Min(lo, *p.B), math.Max(hi, *p.B)
		}
	}
	step := niceStep((hi - lo) / 4)
	lo, hi = math.Floor(lo/step)*step, math.Ceil(hi/step)*step
	if hi-lo < step {
		hi = lo + step
	}
	y := func(r float64) float64 { return padT + (hi-r)/(hi-lo)*(chartH-padT-padB) }
	x := func(i int) float64 {
		if len(pts) == 1 {
			return chartW - padR
		}
		return padL + float64(i)/float64(len(pts)-1)*(chartW-padL-padR)
	}

	c := Chart{Points: len(pts), ZeroY: y(0), First: pts[0].Date, Last: pts[len(pts)-1].Date}
	for r := lo; r <= hi+step/2; r += step {
		c.Ticks = append(c.Ticks, Tick{Y: y(r), Label: fmt.Sprintf("%+.0f%%", r*100)})
	}
	var path, bpath strings.Builder
	for i, p := range pts {
		fmt.Fprintf(&path, "%s%.1f %.1f ", map[bool]string{true: "M", false: "L"}[i == 0], x(i), y(p.P))
		if p.B != nil {
			cmd := "L"
			if bpath.Len() == 0 {
				cmd = "M"
			}
			fmt.Fprintf(&bpath, "%s%.1f %.1f ", cmd, x(i), y(*p.B))
			c.BenchEndY, c.BenchEndLabel = y(*p.B), fmt.Sprintf("%+.1f%%", *p.B*100)
		}
	}
	last := pts[len(pts)-1]
	c.Path, c.BenchPath = strings.TrimSpace(path.String()), strings.TrimSpace(bpath.String())
	c.EndY, c.EndLabel = y(last.P), fmt.Sprintf("%+.1f%%", last.P*100)
	// Keep the two end labels from overlapping.
	if c.BenchPath != "" && math.Abs(c.EndY-c.BenchEndY) < 12 {
		if c.EndY <= c.BenchEndY {
			c.EndY, c.BenchEndY = c.EndY-6, c.BenchEndY+6
		} else {
			c.EndY, c.BenchEndY = c.EndY+6, c.BenchEndY-6
		}
	}
	js, err := json.Marshal(pts)
	if err != nil {
		return Chart{}, err
	}
	c.Data = string(js)
	return c, nil
}

func niceStep(raw float64) float64 {
	if raw <= 0 {
		return 0.01
	}
	mag := math.Pow(10, math.Floor(math.Log10(raw)))
	for _, s := range []float64{1, 2, 2.5, 5, 10} {
		if s*mag >= raw {
			return s * mag
		}
	}
	return 10 * mag
}

var funcs = template.FuncMap{
	"ntd": func(v float64) string { return groupThousands(math.Round(v)) },
	"pct": func(v float64) string { return fmt.Sprintf("%+.2f%%", v*100) },
	"money": func(v float64) string {
		if v < 0 {
			return "-NT$" + groupThousands(math.Round(-v))
		}
		return "+NT$" + groupThousands(math.Round(v))
	},
	"rate":  func(v float64) string { return strconv.FormatFloat(v*100, 'f', -1, 64) + "%" },
	"pct0":  func(v float64) string { return fmt.Sprintf("%.1f%%", v*100) },
	"price": func(v float64) string { return fmt.Sprintf("%.2f", v) },
	"sign": func(v float64) string {
		switch {
		case v > 0:
			return "up"
		case v < 0:
			return "down"
		}
		return ""
	},
	"f1":     func(v float64) string { return fmt.Sprintf("%.1f", v) },
	"js":     func(s string) template.JS { return template.JS(s) },
	"chartW": func() float64 { return chartW },
	"chartH": func() float64 { return chartH },
	"padL":   func() float64 { return padL },
	"padR":   func() float64 { return padR },
	"padB":   func() float64 { return padB },
	"sub":    func(a, b float64) float64 { return a - b },
	"diff":   func(a, b float64) float64 { return a - b },
	"inc":    func(i int) int { return i + 1 },
	"pts100": func(v float64) float64 { return v * 100 },
	"page":   PageFile,
}

func groupThousands(v float64) string {
	neg := v < 0
	s := fmt.Sprintf("%.0f", math.Abs(v))
	var out []byte
	for i := range s {
		if i > 0 && (len(s)-i)%3 == 0 {
			out = append(out, ',')
		}
		out = append(out, s[i])
	}
	if neg {
		return "-" + string(out)
	}
	return string(out)
}
