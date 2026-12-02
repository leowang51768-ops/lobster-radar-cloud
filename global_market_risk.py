#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""24h global market risk news collector for Wall Street Ghost."""
from __future__ import annotations
import json, math, re, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT=Path(__file__).resolve().parent
OUT=ROOT/"data"/"global_market_risk.json"
OUT.parent.mkdir(parents=True,exist_ok=True)
TZ_TW=timezone(timedelta(hours=8))
UA="Mozilla/5.0 WallStreetGhost/1.0 (+GitHub Actions)"
ANUE_HEADLINES="https://news.cnyes.com/rss/v1/news/category/headline"

MARKETS={
"US_SOX":("費半","^SOX"),"US_NASDAQ":("NASDAQ","^IXIC"),"US_SP500":("S&P500","^GSPC"),
"US_DOW":("道瓊","^DJI"),"VIX":("VIX","^VIX"),"JP_NIKKEI":("日經225","^N225"),
"KR_KOSPI":("KOSPI","^KS11"),"TW_TAIEX":("台股加權","^TWII"),"HK_HSI":("恆生","^HSI"),
"US10Y":("美債10年殖利率","^TNX"),
"WTI_OIL":("WTI原油","CL=F"),"BRENT_OIL":("布蘭特原油","BZ=F")}
NEWS_QUERIES=[
"global stock market OR Wall Street OR semiconductor market",
"Taiwan stock market OR 台股 OR 台積電 OR 金管會 OR 經濟部",
"Japan stocks Nikkei semiconductor",
"Korea stocks KOSPI Samsung SK hynix semiconductor",
"China Hong Kong stocks market",
"Federal Reserve Powell Treasury yield inflation jobs",
"tariff sanctions export controls chip semiconductor",
"war attack missile earthquake financial market",
"president prime minister central bank governor market statement"]
SEVERE=["war","attack","missile","invasion","military strike","emergency","bank failure","default",
"capital controls","trading halt","market crash","earthquake","tsunami","nuclear","blockade","martial law",
"戰爭","開戰","攻擊","飛彈","入侵","軍事","緊急","銀行倒閉","違約","停止交易","崩盤","地震","海嘯","封鎖","戒嚴"]
NEGATIVE=["tariff","sanction","export ban","export control","restriction","ban","rate hike","hawkish",
"inflation surge","higher than expected","layoff","profit warning","cuts forecast","downgrade","shortage","recall",
"關稅","制裁","禁令","出口管制","限制","升息","鷹派","通膨升溫","高於預期","裁員","下修","砍單","召回","停工","火災"]
POSITIVE=["rate cut","dovish","ceasefire","stimulus","beats forecast","raises forecast","降息","鴿派","停火","刺激政策","優於預期","上修"]
MARKET_WORDS=["stock","market","nasdaq","semiconductor","chip","treasury","yield","fed","taiwan","japan",
"korea","china","hong kong","tsmc","nvidia","apple","台股","股市","半導體","晶片","美債","殖利率","聯準會","日本","韓國","中國","香港","台積電"]
LEADER_WORDS=["president","prime minister","chair","governor","powell","trump","xi jinping","總統","主席","首相","央行總裁","鮑爾","川普","習近平"]

def now_tw(): return datetime.now(TZ_TW)
def fetch_bytes(url,timeout=15):
    req=urllib.request.Request(url,headers={"User-Agent":UA,"Accept":"*/*"})
    with urllib.request.urlopen(req,timeout=timeout) as r:return r.read()
def safe_json(url):
    try:return json.loads(fetch_bytes(url).decode("utf-8","replace"))
    except Exception:return None
def market_snapshot():
    out={}
    for key,(label,symbol) in MARKETS.items():
        enc=urllib.parse.quote(symbol,safe="")
        obj=safe_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?range=2d&interval=5m&includePrePost=true")
        try:
            meta=obj["chart"]["result"][0]["meta"]; price=float(meta.get("regularMarketPrice"))
            prev=float(meta.get("chartPreviousClose") or meta.get("previousClose")); change=price-prev
            pct=(change/prev*100.0) if prev else 0.0
            out[key]={"label":label,"symbol":symbol,"price":round(price,4),"change":round(change,4),"change_pct":round(pct,2)}
        except Exception:
            out[key]={"label":label,"symbol":symbol,"price":None,"change":None,"change_pct":None}
    return out
def google_news_rss(query, verified_queries):
    q=urllib.parse.quote(query)
    url=f"https://news.google.com/rss/search?q={q}+when:1d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
    try:root=ET.fromstring(fetch_bytes(url))
    except Exception:return []
    if root.tag != "rss" or root.find("channel") is None:
        return []
    verified_queries.add(query)
    rows=[]
    for item in root.findall(".//item")[:20]:
        title=(item.findtext("title") or "").strip(); link=(item.findtext("link") or "").strip()
        pub=(item.findtext("pubDate") or "").strip(); src=item.find("source")
        source=(src.text or "").strip() if src is not None and src.text else ""
        try:
            dt=parsedate_to_datetime(pub)
            if dt.tzinfo is None:dt=dt.replace(tzinfo=timezone.utc)
            dt=dt.astimezone(TZ_TW)
        except Exception:dt=now_tw()
        rows.append({"title":title,"url":link,"source":source,"published_at":dt.isoformat(timespec="minutes")})
    return rows
def contains_any(text,words):
    t=text.lower(); return any(w.lower() in t for w in words)
def headline_score(title):
    score=risk=0
    if contains_any(title,MARKET_WORDS):score+=2
    if contains_any(title,LEADER_WORDS):score+=1
    if contains_any(title,NEGATIVE):risk+=2;score+=2
    if contains_any(title,SEVERE):risk+=4;score+=3
    if contains_any(title,POSITIVE):score+=1
    return score,risk
def collect_news(verified_queries):
    seen=set(); rows=[]; cutoff=now_tw()-timedelta(hours=30)
    for query in NEWS_QUERIES:
        for r in google_news_rss(query, verified_queries):
            key=re.sub(r"\s+"," ",r["title"].lower()).strip()
            if not key or key in seen:continue
            seen.add(key)
            try:dt=datetime.fromisoformat(r["published_at"])
            except Exception:dt=now_tw()
            if dt<cutoff:continue
            score,risk=headline_score(r["title"])
            if score<2:continue
            r["importance"]=score;r["risk_score"]=risk;rows.append(r)
    rows.sort(key=lambda r:(r["risk_score"],r["importance"],r["published_at"]),reverse=True)
    return rows[:18]
def collect_oil_watch(verified_queries):
    """Oil headlines are observation-only; they never change the risk score."""
    rows=[];seen=set();cutoff=now_tw()-timedelta(hours=30)
    for r in google_news_rss("crude oil Brent WTI price inflation OR 原油 油價 通膨", verified_queries):
        title=str(r.get("title") or "").strip()
        if not contains_any(title,["oil","crude","brent","WTI","原油","油價"]):continue
        if not str(r.get("url") or "").startswith("http") or title.lower() in seen:continue
        try: dt=datetime.fromisoformat(r["published_at"])
        except (ValueError,TypeError,KeyError):continue
        if dt<cutoff:continue
        seen.add(title.lower());rows.append(r)
        if len(rows)==3:break
    return rows

def collect_anue_headlines(existing_news, previous):
    """Add recent Anue headlines independently of the risk-score inputs."""
    now = now_tw()
    cutoff = now - timedelta(hours=6)
    try:
        channel = ET.fromstring(fetch_bytes(ANUE_HEADLINES, timeout=6)).find("channel")
        if channel is None:
            raise ValueError("missing RSS channel")
        items = [{
            "title": item.findtext("title", ""),
            "url": item.findtext("link", ""),
            "published_at": item.findtext("pubDate", ""),
        } for item in channel.findall("item")[:50]]
    except (OSError, ET.ParseError, ValueError) as error:
        print(f"Optional Anue feed unavailable: {type(error).__name__}")
        items = previous or []

    def title_key(title):
        title = re.sub(r"\s+-\s+(?:Anue\s*)?鉅亨網\s*$", "", title, flags=re.I)
        return re.sub(r"[\W_]+", "", title.casefold())

    seen = {title_key(item["title"]) for item in existing_news}
    rows = []
    for item in items:
        title = " ".join((item.get("title") or "").split())
        url = (item.get("url") or "").strip()
        try:
            link = urllib.parse.urlsplit(url)
        except ValueError:
            continue
        if link.scheme not in ("https", "http") or link.hostname != "news.cnyes.com" or not re.fullmatch(r"/news/id/\d+/?", link.path):
            continue
        key = title_key(title)
        if not key or key in seen:
            continue
        stamp = item.get("published_at") or ""
        try:
            published = datetime.fromisoformat(stamp) if re.match(r"\d{4}-\d{2}-\d{2}", stamp) else parsedate_to_datetime(stamp)
        except (TypeError, ValueError, OverflowError):
            continue
        if published.tzinfo is None or not cutoff <= published <= now:
            continue
        seen.add(key)
        rows.append({"title": title, "url": url, "source": "鉅亨網", "published_at": published.astimezone(TZ_TW).isoformat(timespec="minutes")})
    rows.sort(key=lambda row: row["published_at"], reverse=True)
    return rows[:2]
def q(m,key):
    v=(m.get(key) or {}).get("change_pct")
    return float(v) if isinstance(v,(int,float)) and math.isfinite(float(v)) else None
def compute_risk(markets,news):
    pts=0; reasons=[]
    oil_over_100=[]
    for key in ("WTI_OIL","BRENT_OIL"):
        quote=markets.get(key) or {};price=quote.get("price")
        if isinstance(price,(int,float)) and math.isfinite(price) and price>100:
            oil_over_100.append(f"{quote.get('label') or key} {price:.2f}美元／桶")
    if oil_over_100:
        return "red",max(pts,3),["原油超過100美元／桶："+"、".join(oil_over_100)]
    for key,th,add,label in [
        ("US_SOX",-2.5,2,"費半明顯下跌"),("US_NASDAQ",-2.0,2,"NASDAQ明顯下跌"),
        ("JP_NIKKEI",-2.0,1,"日經明顯下跌"),("KR_KOSPI",-2.0,1,"韓股明顯下跌"),
        ("TW_TAIEX",-2.0,2,"台股明顯下跌"),("HK_HSI",-2.5,1,"港股明顯下跌")]:
        v=q(markets,key)
        if v is not None and v<=th:pts+=add;reasons.append(label)
    vix=(markets.get("VIX") or {}).get("price")
    if isinstance(vix,(int,float)) and vix>=30:pts+=2;reasons.append("VIX進入高檔")
    tnx=(markets.get("US10Y") or {}).get("change")
    if isinstance(tnx,(int,float)) and tnx>=0.12:pts+=2;reasons.append("美債10年殖利率快速上升")
    severe=[n for n in news if n.get("risk_score",0)>=4]
    negative=[n for n in news if n.get("risk_score",0)>=2]
    if severe:pts+=3;reasons.append("出現重大風險新聞")
    elif len(negative)>=3:pts+=2;reasons.append("多則市場負面消息同時發酵")
    return ("red" if pts>=3 else "green"),pts,reasons[:5]
def signed(v):return "—" if v is None else f"{v:+.1f}%"
def ticker_lines(markets,news,level,oil_watch=(),anue=()):
    parts=[]; mtxt=[]
    for k in ["US_SOX","US_NASDAQ","JP_NIKKEI","KR_KOSPI","TW_TAIEX","HK_HSI"]:
        m=markets.get(k) or {}
        if m.get("change_pct") is not None:mtxt.append(f"{m.get('label')} {signed(m.get('change_pct'))}")
    if mtxt:parts.append("｜".join(mtxt))
    tnx=markets.get("US10Y") or {};vix=markets.get("VIX") or {};aux=[]
    if tnx.get("price") is not None:aux.append(f"美債10Y {tnx['price']:.2f}%")
    if vix.get("price") is not None:aux.append(f"VIX {vix['price']:.1f}")
    for k in ("WTI_OIL","BRENT_OIL"):
        oil=markets.get(k) or {}
        price=oil.get("price")
        if isinstance(price,(int,float)) and math.isfinite(price):
            zone="常態參考區" if 70<=price<=80 else "高於常態，觀察" if 80<price<=100 else "超過100美元警戒" if price>100 else "觀察"
            aux.append(f"{oil.get('label') or k} {price:.2f}美元 {signed(oil.get('change_pct'))}（{zone}）")
    if aux:parts.append("｜".join(aux))
    for n in oil_watch[:2]:
        title=re.sub(r"\s+-\s+[^-]{1,45}$","",n["title"]).strip()
        if title:parts.append("油價觀察｜"+title[:80])
    for n in news[:8]:
        title=re.sub(r"\s+-\s+[^-]{1,45}$","",n["title"]).strip()
        if title:parts.append(title[:95])
    if not parts:parts=["目前未取得新的重大市場消息"]
    prefix="⚠ 全球市場風險" if level=="red" else "全球市場正常"
    return [f"{prefix}｜{p}" for p in parts[:10-len(anue)]] + [
        f"鉅亨網｜{item['title'][:95]}" for item in anue
    ]
def compact_market(markets):
    out={}
    for k,m in markets.items():
        pct=m.get("change_pct");bucket=None if pct is None else round(round(float(pct)/0.2)*0.2,1)
        out[k]={"label":m.get("label"),"price":m.get("price"),"change_pct":bucket}
    return out
def load_old():
    try:return json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:return {}
def news_signature(news):
    return {(item.get("title"), item.get("source")) for item in (news or [])}

def main():
    markets=market_snapshot()
    verified_queries=set()
    news=collect_news(verified_queries)
    oil_watch=collect_oil_watch(verified_queries)
    healthy_markets=sum(q(markets,k) is not None for k in MARKETS)>=3
    if not healthy_markets or not all(query in verified_queries for query in NEWS_QUERIES) or len(verified_queries)<=len(NEWS_QUERIES):
        print(f"Source check incomplete: markets={healthy_markets}, RSS feeds={len(verified_queries)}. Keeping last published result.")
        return 1

    old=load_old()
    anue=collect_anue_headlines([*news, *oil_watch], old.get("anue_headlines"))
    print(f"Anue headlines in ticker: {len(anue)}")
    level,score,reasons=compute_risk(markets,news)
    payload={"schema":1,"risk_level":level,"risk_score":score,"risk_reasons":reasons,
      "ticker":ticker_lines(markets,news,level,oil_watch,anue),"markets":compact_market(markets),"active_news":news[:12],"oil_watch":oil_watch,"anue_headlines":anue,
      "source_note":"全球市場風險新聞台：僅保留目前仍具市場影響力的消息；舊聞/低影響消息不保留。"}
    checked_at=now_tw().isoformat(timespec="seconds")
    changed=any(old.get(key)!=value for key,value in payload.items())
    news_changed=any(news_signature(old.get(key))!=news_signature(payload[key]) for key in ("active_news","oil_watch","anue_headlines"))
    payload["updated_at"]=checked_at if changed else old.get("updated_at") or checked_at
    payload["checked_at"]=checked_at
    # A legacy timestamp also includes market changes, so it cannot date news.
    payload["news_updated_at"]=checked_at if news_changed else old.get("news_updated_at")
    OUT.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"checked: risk={level} news={len(news)} news_changed={news_changed}")
    return 0
if __name__=="__main__":raise SystemExit(main())
