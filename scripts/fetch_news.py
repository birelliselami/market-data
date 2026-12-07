"""Popüler ABD hisseleri için ücretsiz haber akışlarını (Yahoo Finance RSS, Google News RSS)
ve SEC EDGAR resmi dosyalarını toplayıp news.json'a yazar."""
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import os

# Hisse listesi fetch_prices.py ile ortak (dosyayı çalıştırmadan okunur)
_src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fetch_prices.py"), encoding="utf-8").read()
SYMBOLS = [t.split(":")[1] for t in re.findall(r'"((?:NASDAQ|NYSE):[A-Z.]+)"', _src)]
NAMES = {
    "AAPL": "Apple", "ADBE": "Adobe", "AMD": "AMD", "AMZN": "Amazon", "ASML": "ASML",
    "AVGO": "Broadcom", "CAT": "Caterpillar", "CDNS": "Cadence Design", "COST": "Costco",
    "CRM": "Salesforce", "ETN": "Eaton", "GE": "GE Aerospace", "GOOGL": "Alphabet Google",
    "HD": "Home Depot", "INTC": "Intel", "ISRG": "Intuitive Surgical", "JPM": "JPMorgan",
    "KO": "Coca-Cola", "LLY": "Eli Lilly", "MA": "Mastercard", "META": "Meta Platforms",
    "MSFT": "Microsoft", "NFLX": "Netflix", "NVDA": "Nvidia", "ORCL": "Oracle", "PEP": "PepsiCo",
    "SNPS": "Synopsys", "TMO": "Thermo Fisher", "TSLA": "Tesla", "TSM": "TSMC",
    "UNH": "UnitedHealth", "V": "Visa", "VRT": "Vertiv", "WMT": "Walmart", "XOM": "Exxon Mobil",
    "XYL": "Xylem",
}
SEC_FORMS = {"8-K", "10-Q", "10-K", "6-K", "20-F", "4", "SC 13D", "SC 13G", "S-3", "424B2", "DEF 14A", "NT 10-Q", "NT 10-K"}
UA_WEB = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
UA_SEC = "market-data bot birelliselami@users.noreply.github.com"
NOW = datetime.now(timezone.utc)
CUTOFF = NOW - timedelta(hours=48)
MAX_PER_SYMBOL = 20


def get(url, ua=UA_WEB, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_rss(raw, source_default):
    items = []
    root = ET.fromstring(raw)
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate")
        src = it.find("source")
        source = (src.text.strip() if src is not None and src.text else source_default)
        try:
            dt = parsedate_to_datetime(pub) if pub else None
        except Exception:
            dt = None
        if not title or dt is None or dt < CUTOFF:
            continue
        desc = re.sub(r"<[^>]+>", " ", it.findtext("description") or "")
        desc = re.sub(r"\s+", " ", desc).strip()[:300]
        items.append({"time_utc": iso(dt), "title": title, "source": source, "url": link, "summary": desc})
    return items


def yahoo(sym):
    url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={sym}&region=US&lang=en-US"
    return parse_rss(get(url), "Yahoo Finance")


TIER1_SITES = "site:reuters.com OR site:bloomberg.com OR site:wsj.com OR site:ft.com OR site:cnbc.com OR site:apnews.com OR site:barrons.com OR site:marketwatch.com"
PR_SITES = "site:businesswire.com OR site:prnewswire.com OR site:globenewswire.com"
TOP_SOURCES = ("reuters", "bloomberg", "wall street journal", "wsj", "financial times", "cnbc",
               "associated press", "ap news", "barron", "marketwatch", "the information", "nikkei")
PR_SOURCES = ("business wire", "pr newswire", "globenewswire", "prnewswire")


def gnews(query, label):
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    return parse_rss(get(url), label)


def google(sym):
    return gnews(f'"{NAMES.get(sym, sym)}" stock when:2d', "Google News")


def google_top(sym):
    return gnews(f'"{NAMES.get(sym, sym)}" ({TIER1_SITES}) when:2d', "Google News")


def press(sym):
    return gnews(f'"{NAMES.get(sym, sym)}" ({PR_SITES}) when:3d', "Basın bülteni")


def seekingalpha(sym):
    return parse_rss(get(f"https://seekingalpha.com/api/sa/combined/{sym}.xml"), "Seeking Alpha")


def tier(item):
    s = (item.get("source") or "").lower()
    if any(k in s for k in PR_SOURCES) or item.get("feed") == "press":
        return 1
    if any(k in s for k in TOP_SOURCES):
        return 2
    return 3


def sec_filings(cik_map):
    out = {}
    for sym in SYMBOLS:
        cik = cik_map.get(sym)
        if not cik:
            continue
        try:
            data = json.loads(get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ua=UA_SEC))
        except Exception as e:  # noqa: BLE001
            out[sym] = [{"error": str(e)[:120]}]
            continue
        rec = data.get("filings", {}).get("recent", {})
        rows = []
        for form, fdate, acc, acc_time, doc, desc in zip(
            rec.get("form", []), rec.get("filingDate", []), rec.get("accessionNumber", []),
            rec.get("acceptanceDateTime", []), rec.get("primaryDocument", []), rec.get("primaryDocDescription", []),
        ):
            if form not in SEC_FORMS:
                continue
            try:
                # SEC acceptanceDateTime "Z" ile yazılsa da ABD Doğu saatidir
                dt = datetime.strptime(acc_time[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=ZoneInfo("America/New_York"))
            except Exception:
                dt = datetime.strptime(fdate, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            if dt < NOW - timedelta(days=7):
                break
            url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}"
            rows.append({"time_utc": iso(dt), "form": form, "description": desc or "", "url": url})
        out[sym] = rows[:10]
        time.sleep(0.15)  # SEC: en fazla 10 istek/sn
    return out


def main():
    news = {}
    errors = {}

    def work(sym):
        items, errs = [], []
        for fn in (yahoo, google, google_top, press, seekingalpha):
            try:
                got = fn(sym)
                for it in got:
                    it["feed"] = fn.__name__
                items += got
            except Exception as e:  # noqa: BLE001
                errs.append(f"{fn.__name__}: {str(e)[:100]}")
        seen, uniq = set(), []
        # Aynı haber birden çok kaynaktan gelirse en güvenilir (düşük tier) olan kalır
        for it in sorted(items, key=lambda x: (tier(x), x["time_utc"]), reverse=False):
            key = re.sub(r"\W+", "", re.sub(r" - [^-]+$", "", it["title"]).lower())[:70]
            if key in seen:
                continue
            seen.add(key)
            it["tier"] = tier(it)
            uniq.append(it)
        uniq.sort(key=lambda x: x["time_utc"], reverse=True)
        top = [x for x in uniq if x["tier"] <= 2][:MAX_PER_SYMBOL]
        rest = [x for x in uniq if x["tier"] == 3][: max(0, MAX_PER_SYMBOL - len(top))]
        return sym, sorted(top + rest, key=lambda x: x["time_utc"], reverse=True), errs

    with ThreadPoolExecutor(max_workers=4) as ex:
        for sym, items, errs in ex.map(work, SYMBOLS):
            news[sym] = items
            if errs:
                errors[sym] = errs

    try:
        tick = json.loads(get("https://www.sec.gov/files/company_tickers.json", ua=UA_SEC))
        cik_map = {v["ticker"].upper(): int(v["cik_str"]) for v in tick.values()}
        filings = sec_filings(cik_map)
    except Exception as e:  # noqa: BLE001
        filings, errors["SEC"] = {}, [str(e)[:200]]

    out = {
        "fetched_at_utc": iso(NOW),
        "window": "haberler son 48 saat, SEC dosyaları son 7 gün",
        "sources": ["SEC EDGAR (resmi)", "Şirket basın bültenleri (Business Wire, PR Newswire, GlobeNewswire)", "Reuters/Bloomberg/WSJ/FT/CNBC/AP/Barron's/MarketWatch (Google News üzerinden)", "Yahoo Finance RSS", "Seeking Alpha RSS", "Google News RSS"],
        "tier_legend": {"1": "basın bülteni (şirketin kendisi ya da iş ortağı; resmi SEC dosyaları sec_filings içinde)", "2": "birinci sınıf haber ajansı/gazete", "3": "diğer"},
        "news": news,
        "sec_filings": filings,
        "errors": errors,
    }
    with open("news.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    total = sum(len(v) for v in news.values())
    print(f"{total} haber, {sum(len(v) for v in filings.values())} SEC dosyası, hata: {list(errors)}")


if __name__ == "__main__":
    main()
