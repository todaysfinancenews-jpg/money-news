"""Every 5 minutes: read free news feeds, write market and tech headlines to news.js for posts.html."""
import json, os, re, sys, time, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

HERE = os.path.dirname(os.path.abspath(__file__))
CNBC = "https://www.cnbc.com/id/%s/device/rss/rss.html"
FEEDS = [("CNBC", CNBC % 100003114), ("CNBC", CNBC % 10000664), ("CNBC", CNBC % 20910258), ("CNBC", CNBC % 19854910),
         ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
         ("TechCrunch", "https://techcrunch.com/feed/")]
# shortcut: keyword matching, switch to a real classifier if off-topic headlines get through
TAGS = [(r"bitcoin|crypto|ethereum", "#Crypto"), (r"nvidia", "#Nvidia"), (r"tesla", "#Tesla"), (r"apple", "#Apple"),
        (r"chips?|semiconductors?|tsmc|intel|amd", "#Semiconductors"), (r"ai|openai|anthropic|chatgpt|gemini", "#AI"),
        (r"fed|fomc|powell|rate (?:cut|hike)s?|interest rates?", "#Fed"), (r"inflation|cpi", "#Inflation"),
        (r"oil|crude|opec|brent", "#Oil"), (r"gold|silver", "#Gold"), (r"earnings|revenue|profits?", "#Earnings"),
        (r"ipos?", "#IPO"), (r"jobs report|unemployment|payrolls|layoffs", "#Economy"),
        (r"stocks?|s&p|nasdaq|dow|wall street|stock markets?|shares|investors?|bonds?|treasury|yields?", "#StockMarket"),
        (r"housing|mortgages?", "#Housing"), (r"economy|gdp|tariffs?|recession", "#Economy"), (r"microsoft|google|alphabet|amazon|meta|startups?|tech", "#Tech")]
SKIP = re.compile(r"^(my|i|i'm|we|our|how do you)\b|moneyist|newsletter|cramer|stocks? to buy|here's how to trade", re.I)

def tags(title):
    found = [t for p, t in TAGS if re.search(r"\b(?:%s)\b" % p, title, re.I)]
    return list(dict.fromkeys(found))[:2]

def parse(source, raw, now):
    for it in ET.fromstring(raw).iter("item"):
        title = " ".join((it.findtext("title") or "").split()).replace("\u2019", "'").replace("\u2018", "'")
        link = (it.findtext("link") or "").strip().split("?")[0]
        try:
            when = parsedate_to_datetime(it.findtext("pubDate"))
            fresh = now - when < timedelta(hours=36)
        except (TypeError, ValueError):
            continue
        tg = tags(title)
        if fresh and tg and link.startswith("https://") and not SKIP.search(title) and len(title) <= 200:
            yield {"id": link, "at": int(when.timestamp()), "source": source,
                   "text": "%s\n\nVia %s: %s\n\n%s" % (title, source, link, " ".join(tg))}

def update():
    items, ok, now = {}, 0, datetime.now(timezone.utc)
    for source, url in FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (rss reader)"})
            with urllib.request.urlopen(req, timeout=20) as r:
                for i in parse(source, r.read(3_000_000), now):
                    items.setdefault(i["id"], i)
            ok += 1
        except Exception as e:  # one broken feed must not stop the others
            print("feed failed:", url, e, flush=True)
    if not ok:
        return  # keep the old list; the page shows that it is out of date
    news = sorted(items.values(), key=lambda i: -i["at"])[:40]
    tmp = os.path.join(HERE, "news.js.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("showNews(%s)" % json.dumps({"checked": int(time.time()), "items": news}))
    os.replace(tmp, os.path.join(HERE, "news.js"))
    print(time.strftime("%H:%M"), len(news), "headlines from", ok, "of", len(FEEDS), "feeds", flush=True)

assert tags("Nvidia shares fall") == ["#Nvidia", "#StockMarket"] and tags("He said it rained") == []
_x = b"<rss><item><title>Fed holds rates</title><link>https://a.b/c?mod=1</link><pubDate>Thu, 31 Dec 2026 12:00:00 GMT</pubDate></item></rss>"
assert [i["id"] for i in parse("T", _x, datetime(2026, 12, 31, 13, tzinfo=timezone.utc))] == ["https://a.b/c"]
assert not list(parse("T", _x, datetime(2027, 1, 5, tzinfo=timezone.utc)))

if __name__ == "__main__":
    while True:
        update()
        if "--once" in sys.argv:
            break
        time.sleep(300)
