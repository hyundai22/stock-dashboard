"""
Flask 백엔드 서버
- 국내 주식/지수: 네이버 증권 API (무료, 안정적)
- 미국 주식/ETF: Yahoo Finance API (무료)
- 환율: exchangerate-api.com (무료)
- 공포탐욕: CNN (무료)
- 미국채: stooq.com (무료)

실행: python server.py
접속: http://localhost:5000
"""
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS
import requests, json, os, re, time
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

app = Flask(__name__)
CORS(app)

KST       = timezone(timedelta(hours=9))
BASE_DIR  = os.path.dirname(os.path.abspath(__file__))
ALERT_LOG = os.path.join(BASE_DIR, "alerts.json")
FINNHUB_KEY = os.environ.get("FINNHUB_KEY", "여기에_FINNHUB_API_KEY_입력")

# ── 캐시 ──
_cache = {}
CACHE_TTL = 60

def cached(key, fn, ttl=CACHE_TTL):
    now = time.time()
    if key in _cache and now - _cache[key]['t'] < ttl:
        return _cache[key]['v']
    v = fn()
    _cache[key] = {'v': v, 't': now}
    return v

YH_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}
NV_HEADERS = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X)"}

# ============================================================
# 네이버 증권 API — 국내 주식/지수
# ============================================================
def naver_stock(code):
    """네이버 증권 종목 시세"""
    try:
        url = f"https://m.stock.naver.com/api/stock/{code}/basic"
        r = requests.get(url, headers=NV_HEADERS, timeout=6)
        d = r.json()
        price   = float(str(d.get("closePrice","0")).replace(",",""))
        chg_val = float(str(d.get("compareToPreviousClosePrice","0")).replace(",",""))
        prev    = price - chg_val
        chg_pct = round(chg_val / prev * 100, 2) if prev else 0
        high52  = float(str(d.get("fiftyTwoWeekHighPrice","0")).replace(",",""))
        low52   = float(str(d.get("fiftyTwoWeekLowPrice","0")).replace(",",""))
        if price == 0: return None
        return {
            "price": price, "chg": chg_pct, "prev": prev,
            "high52": high52, "low52": low52,
        }
    except:
        return None

def naver_index(code):
    """네이버 증권 지수"""
    try:
        url = f"https://m.stock.naver.com/api/index/{code}/basic"
        r = requests.get(url, headers=NV_HEADERS, timeout=6)
        d = r.json()
        price   = float(str(d.get("closePrice","0")).replace(",",""))
        chg_val = float(str(d.get("compareToPreviousClosePrice","0")).replace(",",""))
        prev    = price - chg_val
        chg_pct = round(chg_val / prev * 100, 2) if prev else 0
        high52  = float(str(d.get("fiftyTwoWeekHighPrice","0")).replace(",",""))
        low52   = float(str(d.get("fiftyTwoWeekLowPrice","0")).replace(",",""))
        hi_day  = float(str(d.get("highPrice","0")).replace(",",""))
        lo_day  = float(str(d.get("lowPrice","0")).replace(",",""))
        if price == 0: return None
        return {
            "price": price, "chg": chg_pct, "prev": prev,
            "high52": high52, "low52": low52,
            "hi": hi_day, "lo": lo_day,
        }
    except:
        return None

# ============================================================
# Yahoo Finance — 미국 주식/ETF
# ============================================================
def yh_single(sym):
    """Yahoo Finance v8/chart — 단일 심볼 조회 (v7보다 안정적)"""
    try:
        url = f"https://query2.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range=5d"
        r = requests.get(url, headers=YH_HEADERS, timeout=8)
        if r.status_code != 200:
            return None
        d = r.json()
        res = d.get("chart", {}).get("result", [])
        if not res:
            return None
        meta  = res[0].get("meta", {})
        price = float(meta.get("regularMarketPrice") or 0)
        prev  = float(meta.get("previousClose") or meta.get("chartPreviousClose") or 0)
        hi52  = float(meta.get("fiftyTwoWeekHigh") or 0)
        lo52  = float(meta.get("fiftyTwoWeekLow") or 0)
        chg   = round((price - prev) / prev * 100, 2) if prev else 0
        if not price:
            return None
        return {
            "price":  round(price, 2),
            "chg":    chg,
            "prev":   round(prev, 2),
            "high52": round(hi52, 2),
            "low52":  round(lo52, 2),
        }
    except Exception as e:
        print(f"    ⚠️ Yahoo {sym}: {e}")
        return None


def yh_batch(symbols):
    """Yahoo Finance 병렬 조회 — v8/chart 개별 호출"""
    results = {}
    with ThreadPoolExecutor(max_workers=min(len(symbols), 10)) as ex:
        futures = {ex.submit(yh_single, sym): sym for sym in symbols}
        for future in as_completed(futures, timeout=20):
            sym = futures[future]
            try:
                data = future.result(timeout=10)
                if data:
                    results[sym] = data
            except Exception as e:
                print(f"    ⚠️ {sym} 타임아웃: {e}")
    print(f"  ✅ Yahoo: {len(results)}/{len(symbols)}개 조회")
    return results

def yh_candle(sym, days=30):
    """Yahoo Finance 캔들 데이터"""
    try:
        url = f"https://query2.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range={days}d"
        r = requests.get(url, headers=YH_HEADERS, timeout=8)
        d = r.json()
        result = d.get("chart",{}).get("result",[])
        if not result: return []
        ts     = result[0].get("timestamp",[])
        closes = result[0].get("indicators",{}).get("quote",[{}])[0].get("close",[])
        return [{"t":t,"c":round(c,2)} for t,c in zip(ts,closes) if c]
    except:
        return []

# ============================================================
# 기타 데이터
# ============================================================
def get_fx():
    try:
        r = requests.get("https://api.exchangerate-api.com/v4/latest/USD", timeout=8)
        d = r.json().get("rates",{})
        krw = float(d.get("KRW") or 0)
        jpy = float(d.get("JPY") or 0)
        if not krw: return {}
        krw_1000_jpy = round(jpy / krw * 1000, 2)
        return {
            "USD_KRW": round(krw,0),
            "KRW1000_JPY": krw_1000_jpy,
        }
    except:
        return {}

def get_fg():
    """공포탐욕지수 — CNN 메인, Alternative.me 폴백"""
    kr = {"Extreme Fear":"극도 공포","Fear":"공포","Neutral":"중립",
          "Greed":"탐욕","Extreme Greed":"극도 탐욕"}
    # CNN 시도
    for url in [
        "https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
        "https://money.cnn.com/data/fear-and-greed/",
    ]:
        try:
            r = requests.get(url, headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}, timeout=8)
            if r.status_code == 200 and "fear_and_greed" in r.text:
                d = r.json()
                score  = round(float(d["fear_and_greed"]["score"]))
                rating = d["fear_and_greed"]["rating"]
                return {"score": score, "label": kr.get(rating, rating)}
        except:
            pass
    # Alternative.me 폴백 (암호화폐 기반이지만 전통시장과 상관관계 높음)
    try:
        r = requests.get("https://api.alternative.me/fng/?limit=1", timeout=8)
        d = r.json()
        score = int(d["data"][0]["value"])
        lbl   = d["data"][0]["value_classification"]
        lbl_kr = {"Extreme Fear":"극도 공포","Fear":"공포","Neutral":"중립",
                  "Greed":"탐욕","Extreme Greed":"극도 탐욕"}.get(lbl, lbl)
        return {"score": score, "label": lbl_kr, "source": "alternative.me"}
    except:
        pass
    return {"score": 0, "label": "N/A"}

def get_bond():
    try:
        r = requests.get(
            "https://stooq.com/q/d/l/?s=10yt.b&i=d",
            headers={"User-Agent":"Mozilla/5.0"}, timeout=8
        )
        lines = [l for l in r.text.strip().split("\n") if l and "Date" not in l]
        if len(lines) >= 2:
            last = lines[-1].split(",")
            prev = lines[-2].split(",")
            val  = float(last[4]) if len(last)>4 else 0
            pv   = float(prev[4]) if len(prev)>4 else val
            if val: return {"price": val, "chg": round(val-pv,3)}
    except:
        pass
    return {"price": 0, "chg": 0}

def get_news():
    import feedparser
    items = []
    feeds = [
        ("연합뉴스", "https://www.yna.co.kr/rss/economy.xml"),
        ("한국경제", "https://rss.hankyung.com/economy.xml"),
        ("매일경제", "https://www.mk.co.kr/rss/30000001/"),
        ("Reuters",  "https://feeds.reuters.com/reuters/businessNews"),
        ("CNBC",     "https://www.cnbc.com/id/10001147/device/rss/rss.html"),
    ]
    kw_up   = ["상승","호재","급등","개선","증가","성장","수혜","돌파","신고","완화","surge","rise","gain"]
    kw_down = ["하락","악재","급락","부진","감소","위기","우려","침체","폭락","fall","drop","decline"]
    kw_urg  = ["긴급","속보","금리결정","폭락","패닉","crash","emergency"]
    irrel   = ["코인","비트코인","연예","스포츠","날씨","사건사고","맛집","여행","군사"]
    company_map = {
        "삼성전자":["005930.KS"],"SK하이닉스":["000660.KS"],
        "현대차":["005380.KS"],"기아":["000270.KS"],
        "LG에너지솔루션":["373220.KS"],"카카오":["035720.KS"],
        "Nvidia":["NVDA"],"Apple":["AAPL"],"Tesla":["TSLA"],
        "Microsoft":["MSFT"],"Meta":["META"],"Amazon":["AMZN"],
        "반도체":["NVDA","AMD","SOXX"],"2차전지":["TSLA"],
    }
    import email.utils
    now_utc = datetime.now(timezone.utc)

    for source, url in feeds:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:8]:
                title = getattr(entry,'title','').strip()
                link  = getattr(entry,'link','').strip()
                if not title or not link or not source: continue
                if any(k in title for k in irrel): continue

                pub = getattr(entry,'published','') or getattr(entry,'updated','')
                mins_ago = -1
                try:
                    dt = email.utils.parsedate_to_datetime(pub)
                    if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
                    mins_ago = int((now_utc - dt).total_seconds() / 60)
                except: pass

                sentiment = "중립"
                if any(k in title for k in kw_urg):   sentiment = "긴급"
                elif any(k in title for k in kw_up):   sentiment = "호재"
                elif any(k in title for k in kw_down): sentiment = "악재"

                related = []
                for company, syms in company_map.items():
                    if company.lower() in title.lower():
                        related.extend(syms)
                related = list(dict.fromkeys(related))[:3]

                items.append({
                    "title": title, "source": source,
                    "link": link, "sentiment": sentiment,
                    "related": related, "mins_ago": mins_ago,
                })
        except: pass
    return items[:25]

def get_dart():
    items = []
    try:
        r = requests.get(
            "https://dart.fss.or.kr/dsac001/mainAll.do",
            headers={"User-Agent":"Mozilla/5.0"}, timeout=10
        )
        # DART HTML 구조 파싱 (여러 패턴 시도)
        titles = re.findall(r'class="title"[^>]*>\s*([^<]+?)\s*</a>', r.text)
        if not titles:
            titles = re.findall(r'tdTitle[^>]*>.*?href=[^>]*>([^<]+)</a>', r.text, re.DOTALL)
        corps  = re.findall(r'class="corp"[^>]*>\s*([^<]+?)\s*</a>', r.text)
        if not corps:
            corps = re.findall(r'corpNm[^>]*>([^<]+)</', r.text)
        links  = re.findall(r'href="(/dsaf001/main\.do\?rcpNo=[^"]+)"', r.text)
        if not links:
            links = re.findall(r'rcpNo=([\d]+)', r.text)
            links = [f"/dsaf001/main.do?rcpNo={l}" for l in links]
        high_kw = ["자사주","유상증자","무상증자","배당","합병","상장폐지","최대주주"]
        tip_map = {
            "자사주 매입":("호재","💡 주가 부양 의지"),
            "유상증자":   ("악재","⚠️ 주식 희석. 단기 악재"),
            "무상증자":   ("호재","💡 주주 환원. 심리적 호재"),
            "배당":       ("호재","💡 주주 환원 강화"),
            "합병":       ("중립","💡 시너지 기대, 변동성 주의"),
            "상장폐지":   ("악재","🚨 즉시 매도 검토"),
            "최대주주":   ("중립","⚠️ 경영권 변동 주시"),
        }
        for i,(title,corp) in enumerate(zip(titles[:15],corps[:15])):
            title,corp = title.strip(),corp.strip()
            if not title or not corp: continue
            if not any(kw in title for kw in high_kw): continue
            link = f"https://dart.fss.or.kr{links[i]}" if i<len(links) else "https://dart.fss.or.kr"
            sentiment,tip = "중립",""
            for kw,(sent,t) in tip_map.items():
                if kw in title: sentiment,tip=sent,t; break
            items.append({"corp":corp,"title":title,"link":link,"sentiment":sentiment,"tip":tip})
    except: pass
    return items

# ============================================================
# 메인 시장 데이터 — 병렬 수집
# ============================================================
def fetch_market_data():
    # 미국 심볼 배치
    US_SYMS = {
        # 빅테크
        "Nvidia":"NVDA","Apple":"AAPL","Microsoft":"MSFT",
        "Meta":"META","Amazon":"AMZN","Alphabet":"GOOGL",
        # AI/반도체
        "AMD":"AMD","TSMC":"TSM","Broadcom":"AVGO",
        # EV/에너지
        "Tesla":"TSLA",
        # 금융
        "JPMorgan":"JPM","Berkshire":"BRK-B",
        # ETF (섹터 대표)
        "반도체ETF":"SOXX","나스닥ETF":"QQQ",
    }
    INDEX_SYMS = ["QQQ","SPY","DIA","SOXX","USO","GLD","^VIX","^TNX","^GSPC","^IXIC"]
    all_us_syms = list(US_SYMS.values()) + INDEX_SYMS

    # 국내 주식 심볼
    KR_SYMS = {
        # 반도체/IT
        "삼성전자":"005930","SK하이닉스":"000660",
        "한미반도체":"042700","HPSP":"403870",
        # 2차전지/에너지
        "LG에너지솔루션":"373220","삼성SDI":"006400",
        "에코프로비엠":"247540","포스코퓨처엠":"003670",
        # 자동차
        "현대차":"005380","기아":"000270",
        # 바이오/제약
        "삼성바이오로직스":"207940","셀트리온":"068270",
        "유한양행":"000100","한미약품":"128940",
        # 금융
        "KB금융":"105560","신한지주":"055550",
        # 소비/IT서비스
        "카카오":"035720","NAVER":"035420",
        # 철강/소재
        "POSCO홀딩스":"005490",
    }

    # 병렬 수집
    results = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {
            ex.submit(naver_index, "KOSPI"):  "kospi",
            ex.submit(naver_index, "KOSDAQ"): "kosdaq",
            ex.submit(yh_batch, all_us_syms): "us_batch",
            ex.submit(get_fx):   "fx",
            ex.submit(get_fg):   "fg",
            ex.submit(get_bond): "bond",
        }
        # 국내 주식 병렬
        kr_futures = {ex.submit(naver_stock, code): name for name, code in KR_SYMS.items()}
        futures.update(kr_futures)

        for future in as_completed(futures, timeout=25):
            key = futures[future]
            try:
                results[key] = future.result()
            except Exception as e:
                print(f"  ⚠️ {key} 오류: {e}")
                results[key] = None

    # 결과 조합
    us  = results.get("us_batch") or {}
    fx  = results.get("fx") or {}
    fg  = results.get("fg") or {"score":0,"label":"N/A"}
    bnd = results.get("bond") or {"price":0,"chg":0}

    # 국내 종목 조합
    kr_stocks = []
    for name, code in KR_SYMS.items():
        data = results.get(name)
        if data:
            kr_stocks.append({**data, "name": name, "sym": code})

    # 미국 종목 조합
    us_stocks = []
    for name, sym in US_SYMS.items():
        data = us.get(sym)
        if data:
            us_stocks.append({**data, "name": name, "sym": sym})

    # 지수
    def idx(d):
        return d if d else {"price":0,"chg":0,"prev":0,"high52":0,"low52":0}

    kospi  = results.get("kospi")
    kosdaq = results.get("kosdaq")

    # VIX 실제값 (^VIX or VXX)
    vix_data = us.get("^VIX") or us.get("VXX")

    return {
        "indices": {
            "KOSPI":  idx(kospi),
            "KOSDAQ": idx(kosdaq),
            "NASDAQ": us.get("QQQ"),
            "SP500":  us.get("SPY"),
            "DOW":    us.get("DIA"),
            "SOXX":   us.get("SOXX"),
        },
        "kr_stocks": kr_stocks,
        "us_stocks": us_stocks,
        "fx":  fx,
        "commodities": {
            "WTI":  us.get("USO"),
            "GOLD": us.get("GLD"),
        },
        "bonds": bnd,
        "vix":   vix_data,
        "fear_greed": fg,
        "updated": datetime.now(KST).strftime("%Y.%m.%d %H:%M:%S"),
    }

# ============================================================
# API 엔드포인트
# ============================================================
@app.route('/')
def index():
    return send_from_directory(BASE_DIR, 'dashboard.html')

@app.route('/api/market')
def api_market():
    return jsonify(cached("market", fetch_market_data, ttl=60))

@app.route('/api/candle/<sym>')
def api_candle(sym):
    # 국내 주식은 네이버 차트, 미국은 Yahoo
    kr_codes = {"005930","000660","373220","005380","042700","035720","005490","068270"}
    if sym in kr_codes:
        # 네이버 차트 API
        try:
            url = f"https://m.stock.naver.com/api/stock/{sym}/price?pageSize=30&page=1"
            r = requests.get(url, headers=NV_HEADERS, timeout=8)
            d = r.json()
            items = d.get("prices", [])
            candles = []
            for item in reversed(items):
                t = item.get("localDate","")
                c = float(str(item.get("closePrice","0")).replace(",",""))
                if t and c:
                    try:
                        dt = datetime.strptime(t, "%Y%m%d")
                        candles.append({"t": int(dt.timestamp()), "c": c})
                    except: pass
            return jsonify({"candles": candles, "sym": sym})
        except Exception as e:
            return jsonify({"candles": [], "sym": sym, "error": str(e)})
    else:
        candles = yh_candle(sym, days=30)
        return jsonify({"candles": candles, "sym": sym})

@app.route('/api/news')
def api_news():
    return jsonify({"news": cached("news", get_news, ttl=300)})

@app.route('/api/dart')
def api_dart():
    return jsonify({"dart": cached("dart", get_dart, ttl=300)})

@app.route('/api/alerts')
def api_alerts():
    try:
        if os.path.exists(ALERT_LOG):
            with open(ALERT_LOG,'r',encoding='utf-8') as f:
                logs = json.load(f)
            return jsonify({"alerts": logs})
    except: pass
    return jsonify({"alerts": []})

@app.route('/api/debug')
def api_debug():
    """데이터 소스 상태 확인 — http://localhost:5000/api/debug"""
    try:
        d = cached("market", fetch_market_data)
        if not d:
            return jsonify({"error": "데이터 없음 — 서버 로그 확인"})
        return jsonify({
            "indices":     {k: bool(v and v.get("price")) for k,v in (d.get("indices") or {}).items()},
            "kr_stocks":   len(d.get("kr_stocks") or []),
            "us_stocks":   len(d.get("us_stocks") or []),
            "commodities": {k: bool(v and v.get("price")) for k,v in (d.get("commodities") or {}).items()},
            "vix_ok":      bool(d.get("vix")),
            "fear_greed":  d.get("fear_greed"),
            "fx":          d.get("fx"),
            "bonds":       d.get("bonds"),
            "updated":     d.get("updated"),
        })
    except Exception as e:
        return jsonify({"error": str(e)})


if __name__ == '__main__':
    print("🚀 대시보드 서버 시작!")
    print(f"📌 접속: http://localhost:5000")
    print(f"📌 데이터: 네이버증권(국내) + Yahoo Finance(미국)")
    print(f"📌 파일 위치: {BASE_DIR}")
    print("📌 종료: Ctrl+C\n")
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)
