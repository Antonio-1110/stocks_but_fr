package allocation

import (
	"embed"
	"encoding/json"
	"fmt"
	"html/template"
	"math"
	"os"
	"path/filepath"
	"strings"
	"time"
)

//go:embed templates/allocation.html
var templates embed.FS

var monthLabels = [12]string{"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"}

type page struct {
	*Plan
	Title       string
	GeneratedAt string
	Months      [12]string
	Buckets     []Bucket
	Data        template.JS
}

// calcData is what the calculator script reads.
type calcData struct {
	Stages         []calcStage `json:"stages"`
	WithdrawRate   float64     `json:"withdrawRate"`
	ExpectedReturn float64     `json:"expectedReturn"`
	BridgeAt       float64     `json:"bridgeAt"`
}

type calcStage struct {
	ID    string      `json:"id"`
	Label string      `json:"label"`
	Yield float64     `json:"yield"`
	Month [12]float64 `json:"month"` // NTD per 1M
}

func write(p *Plan, dir string, now time.Time) error {
	cd := calcData{WithdrawRate: p.Cfg.WithdrawRate, ExpectedReturn: p.Cfg.ExpectedReturn, BridgeAt: p.Cfg.BridgeAt}
	for _, s := range p.Stages {
		cd.Stages = append(cd.Stages, calcStage{s.ID, s.Label, round(s.Yield, 5), s.Month})
	}
	for i := range cd.Stages {
		for m := range 12 {
			cd.Stages[i].Month[m] = math.Round(cd.Stages[i].Month[m])
		}
	}
	js, err := json.Marshal(cd)
	if err != nil {
		return err
	}
	tmpl, err := template.New("allocation.html").Funcs(funcs).ParseFS(templates, "templates/allocation.html")
	if err != nil {
		return err
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	path := filepath.Join(dir, "allocation.html")
	f, err := os.Create(path)
	if err != nil {
		return err
	}
	pg := page{Plan: p, Title: "Allocation // TW RADAR", GeneratedAt: now.In(taipei).Format("2006-01-02 15:04") + " Taipei",
		Months: monthLabels, Buckets: Buckets, Data: template.JS(js)}
	if err := tmpl.Execute(f, pg); err != nil {
		f.Close()
		return fmt.Errorf("allocation: %w", err)
	}
	return f.Close()
}

var taipei = func() *time.Location {
	l, err := time.LoadLocation("Asia/Taipei")
	if err != nil {
		return time.FixedZone("CST", 8*3600)
	}
	return l
}()

func round(x float64, n int) float64 {
	p := math.Pow(10, float64(n))
	return math.Round(x*p) / p
}

var funcs = template.FuncMap{
	"pct": func(x float64) string {
		if x == 0 {
			return "–"
		}
		return fmt.Sprintf("%.1f%%", x*100)
	},
	"mulf": func(a, b float64) float64 { return a * b },
	"wt":   func(x float64) string { return fmt.Sprintf("%.0f%%", x*100) },
	"ntd": func(x float64) string {
		if math.Round(x) == 0 {
			return "–"
		}
		return commas(math.Round(x))
	},
	"sum12": func(m [12]float64) float64 {
		var s float64
		for _, x := range m {
			s += x
		}
		return s
	},
	// bar is a 0-100 width for a month's cash against the stage's biggest month.
	"bar": func(x float64, m [12]float64) float64 {
		var top float64
		for _, v := range m {
			top = math.Max(top, v)
		}
		if top <= 0 {
			return 0
		}
		return math.Round(x / top * 100)
	},
	"monthsPaid": func(p [12]bool) string {
		var out []string
		for i, ok := range p {
			if ok {
				out = append(out, monthLabels[i])
			}
		}
		if len(out) == 12 {
			return "every month"
		}
		if len(out) == 0 {
			return "none (reinvests)"
		}
		return strings.Join(out, ", ")
	},
	"links": func(t string) string { return "https://tw.stock.yahoo.com/quote/" + t + "/dividend" },
}

func commas(x float64) string {
	s := fmt.Sprintf("%.0f", math.Abs(x))
	var b strings.Builder
	for i, c := range s {
		if i > 0 && (len(s)-i)%3 == 0 {
			b.WriteByte(',')
		}
		b.WriteRune(c)
	}
	if x < 0 {
		return "-" + b.String()
	}
	return b.String()
}
