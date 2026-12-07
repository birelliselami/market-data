"""Popüler ABD hisselerinin gecikmeli fiyatlarını TradingView'dan çekip prices.json'a yazar."""
import json
import urllib.request
from datetime import datetime, timezone

TICKERS = [
    "NASDAQ:AAPL", "NASDAQ:ADBE", "NASDAQ:AMD", "NASDAQ:AMZN", "NASDAQ:ASML", "NASDAQ:AVGO",
    "NYSE:CAT", "NASDAQ:CDNS", "NASDAQ:COST", "NYSE:CRM", "NYSE:ETN", "NYSE:GE",
    "NASDAQ:GOOGL", "NYSE:HD", "NASDAQ:INTC", "NASDAQ:ISRG", "NYSE:JPM", "NYSE:KO",
    "NYSE:LLY", "NYSE:MA", "NASDAQ:META", "NASDAQ:MSFT", "NASDAQ:NFLX", "NASDAQ:NVDA",
    "NYSE:ORCL", "NASDAQ:PEP", "NASDAQ:SNPS", "NYSE:TMO", "NASDAQ:TSLA", "NYSE:TSM",
    "NYSE:UNH", "NYSE:V", "NYSE:VRT", "NASDAQ:WMT", "NYSE:XOM", "NYSE:XYL",
]
COLUMNS = ["close", "change", "change_abs", "high", "low", "open", "volume", "update_mode"]

body = json.dumps({"symbols": {"tickers": TICKERS}, "columns": COLUMNS}).encode()
req = urllib.request.Request(
    "https://scanner.tradingview.com/america/scan",
    data=body,
    headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
    method="POST",
)
with urllib.request.urlopen(req, timeout=30) as r:
    data = json.load(r)

out = {
    "fetched_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "source": "TradingView scanner (ücretsiz, genelde 15 dk gecikmeli)",
    "prices": {},
}
for row in data.get("data", []):
    sym = row["s"].split(":")[1]
    out["prices"][sym] = dict(zip(COLUMNS, row["d"]))

if len(out["prices"]) < len(TICKERS) - 3:
    raise SystemExit(f"Eksik veri: {len(out['prices'])}/{len(TICKERS)} hisse geldi")

with open("prices.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
print(json.dumps(out, ensure_ascii=False, indent=2))
