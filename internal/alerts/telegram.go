package alerts

import (
	"context"
	"encoding/json"
	"fmt"
	"html"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"
)

// Telegram's limit is 4096 characters per message; stay well under it.
const maxMessage = 3500

type telegram struct {
	token, chatID string
	base          string // https://api.telegram.org, swapped in tests
	client        *http.Client
}

func telegramFromEnv() *telegram {
	token, chat := os.Getenv("TELEGRAM_BOT_TOKEN"), os.Getenv("TELEGRAM_CHAT_ID")
	if token == "" || chat == "" {
		return nil
	}
	return &telegram{token: token, chatID: chat, base: "https://api.telegram.org",
		client: &http.Client{Timeout: 30 * time.Second}}
}

// Send posts one HTML message. Errors never include the token, which is part
// of the request URL.
func (t *telegram) Send(ctx context.Context, msg string) error {
	form := url.Values{
		"chat_id":                  {t.chatID},
		"text":                     {msg},
		"parse_mode":               {"HTML"},
		"disable_web_page_preview": {"true"},
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost,
		t.base+"/bot"+t.token+"/sendMessage", strings.NewReader(form.Encode()))
	if err != nil {
		return fmt.Errorf("telegram: build request")
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	req.Header.Set("User-Agent", "stocks_but_fr-radar (+https://github.com/Antonio-1110/stocks_but_fr)")
	resp, err := t.client.Do(req)
	if err != nil {
		return fmt.Errorf("telegram: %s", strings.ReplaceAll(err.Error(), t.token, "<token>"))
	}
	defer resp.Body.Close()
	var body struct {
		OK          bool   `json:"ok"`
		Description string `json:"description"`
	}
	json.NewDecoder(resp.Body).Decode(&body)
	if resp.StatusCode != http.StatusOK || !body.OK {
		return fmt.Errorf("telegram: HTTP %d: %s", resp.StatusCode, body.Description)
	}
	return nil
}

// format turns one run's changes to a rule into one or more messages: the
// stocks that entered, then the ones that left (issue #105), under a header
// that also says how many are on the list now.
func format(r rule, entered []Hit, left []Left, onNow int, asOf string) []string {
	var counts []string
	if len(entered) > 0 {
		counts = append(counts, fmt.Sprintf("%d new", len(entered)))
	}
	if len(left) > 0 {
		counts = append(counts, fmt.Sprintf("%d left", len(left)))
	}
	counts = append(counts, fmt.Sprintf("%d on the list", onNow))
	head := fmt.Sprintf("<b>%s</b>: %s\n<i>%s</i>\n", html.EscapeString(r.title), strings.Join(counts, " · "), html.EscapeString(asOf))

	var lines []string
	for _, h := range entered {
		lines = append(lines, fmt.Sprintf("\n%s %s\n%s\n", link(h.Ticker, h.Name), html.EscapeString(h.Industry), html.EscapeString(h.Detail)))
	}
	if len(left) > 0 {
		lines = append(lines, fmt.Sprintf("\n<b>Left the list</b> (a stock stays on while it ranks in the top %d)\n", r.exit))
	}
	for _, l := range left {
		now := "no longer passes the filters"
		if l.Rank > 0 {
			now = fmt.Sprintf("now #%d", l.Rank)
		}
		lines = append(lines, fmt.Sprintf("%s · on since %s · %s\n", link(l.Ticker, l.Name), html.EscapeString(l.Since), now))
	}

	var out []string
	var b strings.Builder
	b.WriteString(head)
	for _, line := range lines {
		if b.Len()+len(line) > maxMessage {
			out = append(out, b.String())
			b.Reset()
			b.WriteString(head)
		}
		b.WriteString(line)
	}
	return append(out, b.String())
}

// link is a stock's ticker and name, linked to its Goodinfo page.
func link(ticker, name string) string {
	return fmt.Sprintf("<a href=\"https://goodinfo.tw/tw/StockDetail.asp?STOCK_ID=%s\">%s</a>",
		url.QueryEscape(ticker), html.EscapeString(strings.TrimSpace(ticker+" "+name)))
}
