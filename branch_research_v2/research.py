"""Independent branch research. No order APIs, no network, no edits to legacy DB."""
import argparse, csv, json, math, re, sqlite3
from collections import defaultdict
from datetime import date, datetime, time
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Taipei")
SCHEMA = "ghost-branch-research-v2"
SOURCE = "legacy_moneydj_archive"
WINDOWS = (5, 10, 20, 60)

def day(s):
    return date.fromisoformat(s).isoformat()

def finite(x):
    x = float(x)
    if not math.isfinite(x):
        raise ValueError("non-finite number")
    return x

def ro(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True)

def write_json(path, obj):
    p=Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    tmp=p.with_suffix(p.suffix+".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(p)

def load_codes(path, raw):
    if raw:
        vals=raw.split(",")
    elif path:
        v=json.loads(Path(path).read_text(encoding="utf-8-sig"))
        vals=v.get("stocks",v) if isinstance(v,dict) else v
    else:
        return None
    codes=sorted(set(str(s).strip() for s in vals))
    if not codes or any(not re.fullmatch(r"[0-9]{4,6}",s) for s in codes):
        raise ValueError("Invalid or empty stock universe")
    return codes

def import_csv(dbpath, csvpath, source, evidence, asof):
    """Only authorized, explicitly identified private imports; never mix with archive."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",source) or source==SOURCE:
        raise ValueError("Use a separate source identifier")
    if not evidence.strip():
        raise ValueError("Documented authorization reference required")
    rows={}
    with open(csvpath,encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            d=day(r["date"]); c=r["symbol"].strip(); b=r["branch_id"].strip()
            if d>asof or not re.fullmatch(r"[0-9]{4,6}",c) or not b or not r["branch_name"].strip():
                raise ValueError("Invalid date or identity")
            buy,sell,net=(finite(r[k]) for k in ("buy_lots","sell_lots","net_lots"))
            if min(buy,sell)<0 or abs(buy-sell-net)>0.01: raise ValueError("buy/sell/net mismatch")
            k=(source,d,c,b)
            val=(r["branch_name"].strip(),buy,sell,net,evidence)
            if k in rows and rows[k]!=val: raise ValueError("Conflicting duplicate")
            rows[k]=val
    if not rows: raise ValueError("Empty import")
    p=Path(dbpath); p.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(p) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name IN ('ranking','history','official_prices')").fetchone(): raise ValueError("Never import into legacy archive")
        db.execute("CREATE TABLE IF NOT EXISTS daily(source TEXT, day TEXT, code TEXT, branch TEXT, name TEXT, buy REAL, sell REAL, net REAL, authorization_ref TEXT, PRIMARY KEY(source,day,code,branch))")
        for k,v in rows.items():
            old=db.execute("SELECT name,buy,sell,net,authorization_ref FROM daily WHERE source=? AND day=? AND code=? AND branch=?",k).fetchone()
            if old and old!=v: raise ValueError("Existing record conflict: correction requires separate review")
            db.execute("INSERT OR IGNORE INTO daily VALUES (?,?,?,?,?,?,?,?,?)",k+v)
    return len(rows)

def stats(byday, sessions):
    result={}
    for n in WINDOWS:
        window=sessions[-n:]
        known=[byday[d] for d in window if d in byday]
        result[str(n)]={"expected_sessions":n,"available_calendar_sessions":len(window),
                        "known_sessions":len(known),"complete":len(known)==n,
                        "net_lots":round(sum(known),4) if known else None,
                        "net_is_partial":len(known)!=n}
    streak=0
    for d in reversed(sessions):
        if d not in byday or byday[d]<=0: break
        streak+=1
    return {"windows":result,"positive_streak_observed":streak if sessions and sessions[-1] in byday else None,
            "latest_session_net_lots":byday.get(sessions[-1]) if sessions else None}

def known_before(s, entry):
    try:
        t=datetime.fromisoformat(s)
        if t.tzinfo is None: return False
        return t.astimezone(TZ)<datetime.combine(date.fromisoformat(entry),time(9),TZ)
    except (ValueError,TypeError): return False

def analyze(db, asof, codes=None, imported=None):
    required={"ranking","history","official_prices","stock_status"}
    actual={x[0] for x in db.execute("select name from sqlite_master where type='table'")}
    if not required<=actual: raise ValueError("missing archive tables")
    integrity=db.execute("PRAGMA quick_check").fetchall()
    if integrity!=[("ok",)]: raise ValueError("archive quick_check failed")
    if codes is None:
        codes=sorted(x[0] for x in db.execute("SELECT DISTINCT code FROM official_prices WHERE day<=?",(asof,)))
    codes=set(codes); prices=defaultdict(dict); volumes=defaultdict(dict)
    sessions=sorted(x[0] for x in db.execute("SELECT DISTINCT day FROM official_prices WHERE day<=?",(asof,)))
    pos={d:i for i,d in enumerate(sessions)}
    for d,c,p,v in db.execute("SELECT day,code,close,volume FROM official_prices WHERE day<=?",(asof,)):
        if c in codes and p and math.isfinite(p) and p>0:
            prices[c][d]=p
            if v and math.isfinite(v) and v>0: volumes[c][d]=v
    ranking_days=defaultdict(set); last_rank_day={}; series=defaultdict(dict); names={}; ranks=defaultdict(list); rejected=defaultdict(int)
    for d,c,b,broker,name,buy,sell,net,side,ts in db.execute("SELECT day,code,branch,broker,name,buy,sell,net,side,collected_at FROM ranking WHERE day<=? ORDER BY day",(asof,)):
        if c not in codes: continue
        if d not in pos or None in (buy,sell,net) or not all(math.isfinite(x) for x in (buy,sell,net)) or min(buy,sell)<0 or abs(buy-sell-net)>2 or (side=="buy" and net<0) or (side=="sell" and net>0) or side not in ("buy","sell"):
            rejected["ranking_invalid"]+=1;continue
        k=(SOURCE,c,broker+":"+b)
        names[k]=name; ranking_days[c].add(d);last_rank_day[c]=d
        series[k][d]=net
        ranks[k].append((d,net,ts,side))
    if "queue" in actual:
        for c,b,broker,name in db.execute("SELECT code,branch,broker,name FROM queue"):
            if c in codes and name:
                names.setdefault((SOURCE,c,broker+":"+b),name)
    earliest=sessions[-60] if len(sessions)>=60 else (sessions[0] if sessions else asof)
    for d,c,b,broker,buy,sell,net in db.execute("SELECT day,code,branch,broker,buy,sell,net FROM history WHERE day BETWEEN ? AND ?",(earliest,asof)):
        if c not in codes:continue
        if d not in pos or None in (buy,sell,net) or not all(math.isfinite(x) for x in (buy,sell,net)) or min(buy,sell)<0 or abs(buy-sell-net)>2:
            rejected["history_invalid"]+=1;continue
        k=(SOURCE,c,broker+":"+b)
        if d in series[k] and abs(series[k][d]-net)>2:
            series[k].pop(d);rejected["ranking_history_conflict"]+=1;continue
        series[k].setdefault(d,net)
    if imported:
        with ro(imported) as imp:
            for s,d,c,b,n,net in imp.execute("SELECT source,day,code,branch,name,net FROM daily WHERE day BETWEEN ? AND ?",(earliest,asof)):
                if c in codes and d in pos and math.isfinite(net):
                    k=(s,c,b);series[k][d]=net;names[k]=n

    # Descriptive outcome only. Ranking observed by following session's open;
    # start at next session CLOSE (not an executable signal at prior close).
    def outcomes(k):
        c=k[1]; out={}
        for h in (5,10,20):
            chosen=[];last=-1;pending=0;late=0
            for d,net,ts,side in ranks.get(k,[]):
                if side!="buy" or net<=0: continue
                i=pos[d]+1; j=i+h
                if i>=len(sessions):pending+=1;continue
                if not known_before(ts,sessions[i]):late+=1;continue
                if j>=len(sessions) or any(x not in prices[c] for x in sessions[i:j+1]):pending+=1;continue
                if i<=last:continue
                chosen.append((prices[c][sessions[j]]/prices[c][sessions[i]]-1)*100);last=j
            out[str(h)]={"nonoverlap_samples":len(chosen),"mean_raw_close_return_pct":round(mean(chosen),4) if chosen else None,
                         "positive_fraction":round(sum(x>0 for x in chosen)/len(chosen),4) if chosen else None,
                         "not_yet_mature_or_missing":pending,"late_or_unverified_timestamp":late,
                         "verified_predictive_edge":False}
        return out
    bystock=defaultdict(list)
    for k,values in sorted(series.items()):
        if not values or not names.get(k):continue
        s,c,b=k; item={"source":s,"branch_id":b,"name":names[k],**stats(values,sessions),"latest_evidence_date":max(values),
                       "historical_association":outcomes(k),"key_branch_status":"research_only"}
        v=volumes[c].get(sessions[-1]) if sessions else None
        x=item["latest_session_net_lots"]
        item["latest_session_net_volume_pct"]=round(x*1000/v*100,4) if v and x is not None else None
        bystock[c].append(item)
    stocks={}
    for c in sorted(codes):
        entries=bystock[c]
        entries.sort(key=lambda x:(x["windows"]["20"]["known_sessions"],x["windows"]["20"]["net_lots"] or 0),reverse=True)
        stocks[c]={"latest_ranking_date":last_rank_day.get(c),"ranking_days":len(ranking_days[c]),"latest_official_price_date":max(prices[c],default=None),
                   "data_status":"archive_only" if entries else "missing","branches":entries}
    return {"schema":SCHEMA,"research_only":True,"as_of":asof,"calendar_basis":"archive official price sessions; not a current exchange calendar",
            "calendar_latest":sessions[-1] if sessions else None,"live_ready":False,"auto_collect":"blocked_pending_source_authorization",
            "no_order_or_strategy_changes":True,"stocks":stocks,"summary":{"universe":len(codes),"stocks_with_rankings":sum(bool(x) for x in ranking_days.values()),
                "stocks_with_branch_records":sum(bool(v["branches"]) for v in stocks.values()),"branches":sum(len(v["branches"]) for v in stocks.values()),
                "latest_ranking_date":max(last_rank_day.values(),default=None),"rejected":dict(rejected)},
            "limitations":["Missing dates are not zero; partial sums labelled.","Archive source attribution inferred from legacy collector; imports isolated by source.",
             "Unadjusted close returns, no fees, no held-out proof, not trade results.","No confirmed key-branch designation or fresh collection."]}

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("analyze");a.add_argument("--archive",required=True);a.add_argument("--as-of",required=True,type=day);a.add_argument("--universe");a.add_argument("--codes");a.add_argument("--import-db");a.add_argument("--output",required=True)
    b=sub.add_parser("import");b.add_argument("--private-db",required=True);b.add_argument("--csv",required=True);b.add_argument("--source",required=True);b.add_argument("--authorization-ref",required=True);b.add_argument("--as-of",required=True,type=day)
    q=p.parse_args()
    if q.command=="import":
        print(json.dumps({"validated_rows":import_csv(q.private_db,q.csv,q.source,q.authorization_ref,q.as_of)}));return
    with ro(q.archive) as db:
        report=analyze(db,q.as_of,load_codes(q.universe,q.codes),q.import_db)
    write_json(q.output,report)
    print(json.dumps({**report["summary"],"calendar_latest":report["calendar_latest"],"live_ready":False},ensure_ascii=False))

if __name__=="__main__":main()
