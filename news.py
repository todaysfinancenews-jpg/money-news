"""Read free news feeds and write market and tech headlines to news.json. --publish repeats and pushes to the news branch."""
import json, os, re, subprocess, sys, time, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

HERE = os.path.dirname(os.path.abspath(__file__))
CNBC = "https://www.cnbc.com/id/%s/device/rss/rss.html"
FEEDS = [("CNBC", CNBC % 100003114), ("CNBC", CNBC % 10000664), ("CNBC", CNBC % 20910258), ("CNBC", CNBC % 19854910),
         ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
         ("TechCrunch", "https://techcrunch.com/feed/"),
         ("WSJ", "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain"),
         ("The New York Times", "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml"),
         ("Seeking Alpha", "https://seekingalpha.com/market_currents.xml"),
         ("Bloomberg", "https://feeds.bloomberg.com/markets/news.rss"),
         ("Bloomberg", "https://feeds.bloomberg.com/technology/news.rss")] + [
         ("", "https://news.google.com/rss/search?q=(%s)+when:1h&hl=en-US&gl=US&ceid=US:en" % q) for q in
         ("stocks+OR+markets+OR+Fed+OR+earnings", "AI+OR+Nvidia+OR+chips+OR+Tesla+OR+Apple", "bitcoin+OR+oil+OR+gold+OR+tariffs+OR+economy")]
# Google News lists every site, so keep only known US publishers, plus Reuters and the Financial Times
TRUSTED = re.compile(r"(?:the )?(?:reuters|bloomberg|cnbc|wsj|wall street journal|financial times|associated press|ap news|yahoo|barron|marketwatch|forbes|business insider|cnn|axios|verge|techcrunch|investor's business daily|seeking alpha|benzinga|coindesk|new york times|fortune|motley fool|investopedia|wired|ars technica|engadget|fox business|npr|abc news|cbs news|nbc news|washington post|politico|electrek|9to5mac|macrumors|tom's hardware|pcmag|zdnet|venturebeat|decrypt|the block|investing\.com|thestreet|kiplinger|the hill|semafor|quartz)(?!.*(?:sports|canada|australia|india|uk|africa|singapore|health))", re.I)
# Two tags per post: X's help page recommends no more than 2. At most one $symbol, since X limits those in some cases.
# shortcut: keyword matching, switch to a real classifier if off-topic headlines get through
TICKERS = {"Nvidia": "NVDA", "Tesla": "TSLA", "Apple": "AAPL", "Microsoft": "MSFT", "Google": "GOOGL", "Alphabet": "GOOGL",
           "Amazon": "AMZN", "Meta": "META", "AMD": "AMD", "Intel": "INTC", "Oracle": "ORCL", "Broadcom": "AVGO", "Micron": "MU",
           "Palantir": "PLTR", "Netflix": "NFLX", "Boeing": "BA", "Ford": "F", "General Motors": "GM", "JPMorgan": "JPM",
           "Goldman Sachs": "GS", "Coinbase": "COIN", "Moderna": "MRNA", "Eli Lilly": "LLY", "Pfizer": "PFE", "Walmart": "WMT",
           "Costco": "COST", "Disney": "DIS", "Uber": "UBER", "Exxon": "XOM", "Chevron": "CVX", "Salesforce": "CRM", "Adobe": "ADBE"}
# what the headline mentions, its tag, and the broader tag to pair it with
TOPICS = [(r"bitcoin", "#Bitcoin", "#Crypto"), (r"crypto|ethereum|stablecoins?", "#Crypto", "#Bitcoin"),
          (r"chips?|semiconductors?|tsmc", "#Semiconductors", "#Tech"), (r"ai|openai|anthropic|chatgpt|gemini", "#AI", "#Tech"),
          (r"fed|fomc|powell|rate (?:cut|hike)s?|interest rates?", "#Fed", "#Economy"), (r"inflation|cpi", "#Inflation", "#Economy"),
          (r"tariffs?", "#Tariffs", "#Economy"), (r"oil|crude|opec|brent", "#Oil", "#Economy"), (r"gold|silver", "#Gold", "#Investing"),
          (r"earnings|revenue|profits?", "#Earnings", "#StockMarket"), (r"ipos?", "#IPO", "#StockMarket"),
          (r"housing|mortgages?|real estate", "#RealEstate", "#Economy"), (r"jobs report|unemployment|payrolls|layoffs", "#Jobs", "#Economy"),
          (r"stocks?|s&p|nasdaq|dow|wall street|stock markets?|shares|investors?|bonds?|treasury|yields?", "#StockMarket", "#Investing"),
          (r"economy|gdp|recession", "#Economy", "#Finance"), (r"startups?|tech", "#Tech", "#Startups")]
SKIP = re.compile(r"^(my|i|i'm|we|our|how do you)\b|moneyist|newsletter|cramer|^opinion|^watch|horoscope|soccer|world cup|gold cup|dine-and-dash|\b(?:sensex|nifty|rupees?|ftse|asx|tsx|nikkei|hang seng|kospi|india|indian|asian? (?:stocks?|shares|markets)|european (?:stocks?|shares|markets))\b|\bform 4\b|returns chart|trades for today|watchlists|reverse stock split|nasdaq notice|\b(?:nfl|nba|mlb|draft)\b|stocks? to buy|here's how to trade", re.I)

def tags(title):
    """Two tags: the company's $symbol or the topic first, then a broader one. Empty if the headline is off topic."""
    found = [(t, broad) for p, t, broad in TOPICS if re.search(r"\b(?:%s)\b" % p, title, re.I)]
    named = [(m.start(), "$" + t) for n, t in TICKERS.items() for m in [re.search(r"\b%s\b" % n, title)] if m]
    symbol = re.search(r"\(([A-Z]{2,5})\)", title) if re.search(r"\bstock|shares\b", title, re.I) else None
    first = "$" + symbol[1] if symbol else min(named)[1] if named else None
    if first:
        return [first, found[0][0] if found else "#Stocks"]
    return [found[0][0], found[1][0] if len(found) > 1 else found[0][1]] if found else []

def words(t):
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9.]+", t.lower().replace("'s", "").replace("canadian", "canada")) if len(w) > 1} - {"the", "and", "for", "with", "after", "from", "say", "new", "year", "to", "of", "in", "on", "at", "is", "as", "by", "it", "u.s.", "us", "a"}

def same_story(a, b):
    a, b = words(a), words(b)
    return len(a & b) >= 3 and len(a & b) / min(len(a), len(b)) >= .6

def parse(feed, raw, now):
    for it in ET.fromstring(raw).iter("item"):
        title = " ".join((it.findtext("title") or "").split()).replace("\u2019", "'").replace("\u2018", "'")
        source = feed or (it.findtext("source") or "").strip()
        if not feed:
            title = title.rsplit(" - ", 1)[0]  # Google News adds the publisher to the title
            if not TRUSTED.match(source):
                continue
        link = (it.findtext("link") or "").strip().split("?")[0]
        try:
            when = parsedate_to_datetime(it.findtext("pubDate"))
            fresh = now - when < timedelta(hours=24)
        except (TypeError, ValueError):
            continue
        tg = tags(title)
        if fresh and tg and link.startswith("https://") and not SKIP.search(title) and len(title) <= 200 and "/videos/" not in link:
            yield {"id": link, "at": int(when.timestamp()), "source": source,
                   "text": "%s\n\nVia %s: %s\n\n%s" % (title, source, link, " ".join(tg))}

def update():
    """Merge new stories into news.json and return how many were new."""
    path, now = os.path.join(HERE, "news.json"), datetime.now(timezone.utc)
    try:
        with open(path, encoding="utf-8") as f:
            news = json.load(f)["items"]
    except (OSError, ValueError, KeyError):
        news = []
    own = {name for name, _ in FEEDS if name}
    news = [i for i in news if now.timestamp() - i["at"] < 86400 and (i["source"] in own or TRUSTED.match(i["source"]))
            and not SKIP.search(i["text"].split("\n")[0]) and tags(i["text"].split("\n")[0])]
    for i in news:  # stories saved earlier get the current tags too
        i["text"] = i["text"].rsplit("\n\n", 1)[0] + "\n\n" + " ".join(tags(i["text"].split("\n")[0]))
    found, ok = [], 0
    for source, url in FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (rss reader)"})
            with urllib.request.urlopen(req, timeout=15) as r:
                found += parse(source, r.read(4_000_000), now)
            ok += 1
        except Exception as e:  # one broken feed must not stop the others
            print("feed failed:", url, e, flush=True)
    if not ok:
        return 0  # keep the old file; the page shows that it is out of date
    head, before = (lambda i: i["text"].split("\n")[0]), len(news)
    for i in sorted(found, key=lambda i: -i["at"]):
        if not any(i["id"] == n["id"] or same_story(head(i), head(n)) for n in news):
            news.append(i)
    new = len(news) - before
    news = sorted(news, key=lambda i: -i["at"])[:100]
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"checked": int(time.time()), "items": news}, f)
    os.replace(path + ".tmp", path)
    print(time.strftime("%H:%M"), new, "new,", len(news), "in list,", ok, "of", len(FEEDS), "feeds", flush=True)
    return new

def publish():
    # one commit, replaced each time, so the history does not grow
    for c in (["add", "-f", "news.json"], ["commit", "-q", "--amend", "-m", "Latest news"], ["push", "-q", "-f", "origin", "HEAD:news"]):
        subprocess.run(["git"] + c, check=True, cwd=HERE)

assert tags("Nvidia shares fall") == ["$NVDA", "#StockMarket"] and tags("Trump hikes Canada auto tariffs") == ["#Tariffs", "#Economy"]
assert tags("Why Trade Desk Stock (TTD) fell") == ["$TTD", "#StockMarket"] and tags("Apple and Nvidia join AI pact") == ["$AAPL", "#AI"]
assert tags("He said it rained") == []
_x = b"<rss><item><title>Fed holds rates</title><link>https://a.b/c?mod=1</link><pubDate>Thu, 31 Dec 2026 12:00:00 GMT</pubDate></item></rss>"
assert [i["id"] for i in parse("T", _x, datetime(2026, 12, 31, 13, tzinfo=timezone.utc))] == ["https://a.b/c"]
assert not list(parse("T", _x, datetime(2027, 1, 5, tzinfo=timezone.utc)))

assert same_story("Trump hikes Canada auto tariffs to 35%", "Trump raises tariff on Canada autos to 35%")
assert same_story("Trump hikes Canada auto tariffs to 35%", "Trump to raise tariffs on Canadian cars and auto parts to 35 percent")
assert not same_story("Nvidia shares fall on chip probe", "Tesla shares fall on weak sales")
_g = _x.replace(b"Fed holds rates", b"Fed holds rates - Reuters").replace(b"</item>", b"<source>Reuters</source></item>")
assert [i["text"].split("\n")[0] for i in parse("", _g, datetime(2026, 12, 31, 13, tzinfo=timezone.utc))] == ["Fed holds rates"]
assert not list(parse("", _g.replace(b"Reuters", b"Some Blog"), datetime(2026, 12, 31, 13, tzinfo=timezone.utc)))

assert TRUSTED.match("Yahoo Finance") and TRUSTED.match("The Wall Street Journal") and TRUSTED.match("Reuters")
assert not any(TRUSTED.match(x) for x in ("The Economic Times", "South China Morning Post", "BBC", "Yahoo! Finance Canada", "Investing.com India"))

if __name__ == "__main__":
    end = time.time() + 5.5 * 3600  # GitHub stops a job at 6 hours; the next scheduled run takes over
    while True:
        new = update()
        if "--publish" not in sys.argv:
            break
        try:
            publish()
        except subprocess.CalledProcessError as e:
            print("publish failed, trying again next round:", e, flush=True)
        wait = 300 if new else 60  # nothing new: check again after a minute
        if time.time() + wait > end:
            break
        time.sleep(wait)
