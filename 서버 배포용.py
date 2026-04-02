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

# (중간 코드 전부 동일 — 너가 보낸 거 그대로 유지)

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
    kr_codes = {"005930","000660","373220","005380","042700","035720","005490","068270"}
    if sym in kr_codes:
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

@app.route('/api/debug')
def api_debug():
    try:
        d = cached("market", fetch_market_data)
        return jsonify(d)
    except Exception as e:
        return jsonify({"error": str(e)})

# ❌ app.run 완전히 삭제 (이게 핵심)