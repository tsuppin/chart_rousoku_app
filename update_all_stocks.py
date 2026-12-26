import os
import re
import sys
import json
import time
from datetime import datetime, timedelta, timezone

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

# 設定
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
INDEX_HTML = os.path.join(BASE_DIR, "index.html")
YEARS = 5
JST = timezone(timedelta(hours=9))
STALE_DAYS = 14  # 春節などの長い連休でも古いと誤判定しない日数

# 配信元で株式分割が未調整のことがある銘柄: { code: (分割後の最初の取引日, 分割比率) }
KNOWN_SPLITS = {
    "8227": ("2026-02-18", 3),
}

INDICES_TICKER = {
    "INDEX_N225": "^N225",
    "INDEX_TOPX": "1306.T",
    "INDEX_JPX400": "1591.T",
    "INDEX_GR250": "2516.T",
    "INDEX_REIT": "1343.T",
    "INDEX_DJI": "^DJI",
    "INDEX_IXIC": "^IXIC",
    "INDEX_NDX": "^NDX",
    "INDEX_GSPC": "^GSPC",
    "INDEX_RUT": "^RUT",
    "INDEX_DAX": "^GDAXI",
    "INDEX_FTSE": "^FTSE",
    "INDEX_CAC": "^FCHI",
    "INDEX_STOXX50": "^STOXX50E",
    "INDEX_NIFTY": "^NSEI",
    "INDEX_SENSEX": "^BSESN",
    "INDEX_TWII": "^TWII",
    "INDEX_HSI": "^HSI",
    "INDEX_SSEC": "000001.SS",
    "INDEX_KOSPI": "^KS11",
    "INDEX_ASX200": "^AXJO",
    "INDEX_WTI": "CL=F",
    "INDEX_BRENT": "BZ=F",
    "INDEX_NATGAS": "NG=F",
    "INDEX_GOLD": "GC=F",
    "INDEX_SILVER": "SI=F",
    "INDEX_PLATINUM": "PL=F",
    "INDEX_PALLADIUM": "PA=F",
    "INDEX_COPPER": "HG=F",
    "INDEX_CORN": "ZC=F",
    "INDEX_SOYBEAN": "ZS=F",
    "INDEX_WHEAT": "ZW=F",
    "INDEX_COFFEE": "KC=F",
    "INDEX_SUGAR": "SB=F",
    "INDEX_USDJPY": "JPY=X",
    "INDEX_EURJPY": "EURJPY=X",
    "INDEX_GBPJPY": "GBPJPY=X",
    "INDEX_AUDJPY": "AUDJPY=X",
    "INDEX_NZDJPY": "NZDJPY=X",
    "INDEX_CADJPY": "CADJPY=X",
    "INDEX_CHFJPY": "CHFJPY=X",
    "INDEX_EURUSD": "EURUSD=X",
    "INDEX_GBPUSD": "GBPUSD=X",
    "INDEX_AUDUSD": "AUDUSD=X",
    "INDEX_NZDUSD": "NZDUSD=X",
    "INDEX_USDCHF": "USDCHF=X",
    "INDEX_USDCAD": "USDCAD=X",
    "INDEX_EURGBP": "EURGBP=X",
    "INDEX_BTC": "BTC-USD",
    "INDEX_ETH": "ETH-USD",
    "INDEX_XRP": "XRP-USD",
    "INDEX_SOL": "SOL-USD",
    "INDEX_BNB": "BNB-USD",
    "INDEX_DOGE": "DOGE-USD",
    "INDEX_ADA": "ADA-USD",
    "INDEX_AVAX": "AVAX-USD",
    "INDEX_LINK": "LINK-USD",
    "INDEX_LTC": "LTC-USD",
    "INDEX_BCH": "BCH-USD",
    "INDEX_DOT": "DOT-USD",
    "INDEX_XLM": "XLM-USD",
}

def get_ticker_str(code):
    if code in INDICES_TICKER:
        return INDICES_TICKER[code]
    if re.match(r"^[A-Z-]+$", code):
        return code
    return f"{code}.T"

def write_text(path, text):
    """書き込み途中で止まっても元ファイルが壊れないように置き換える"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)


def fix_split(code, candles):
    """既知の分割が未調整の場合だけ、分割前の価格と出来高を調整する"""
    if code not in KNOWN_SPLITS:
        return
    ex_date, ratio = KNOWN_SPLITS[code]
    before = [c for c in candles if c["time"] < ex_date]
    after = [c for c in candles if c["time"] >= ex_date]
    if not before or not after:
        return
    jump = before[-1]["close"] / after[0]["open"]
    if not ratio * 0.75 < jump < ratio * 1.25:
        return  # 調整済み
    for c in before:
        for k in ("open", "high", "low", "close"):
            c[k] = round(c[k] / ratio, 1)
        c["volume"] *= ratio


def delete_codes(codes):
    """指定した銘柄だけをデータと index.html から削除する（自動では呼ばれない）"""
    with open(INDEX_HTML, "r", encoding="utf-8", newline="") as f:
        html = f.read()
    for code in codes:
        # 引用符まで含めて完全一致（'V' が 'TRV' に一致しないように）
        pattern = rf"'{re.escape(code)}'\s*:\s*\{{\s*'name'[^}}]*\}}[ \t]*,?[ \t]*"
        html, n = re.subn(pattern, "", html)
        path = os.path.join(DATA_DIR, f"{code}.js")
        exists = os.path.exists(path)
        if exists:
            os.remove(path)
        print(f"  {code}: データ{'削除' if exists else 'なし'} / index.html {n}件削除")
    write_text(INDEX_HTML, html)


def update_all():
    import yfinance as yf

    if not os.path.exists(DATA_DIR):
        print(f"Data directory {DATA_DIR} not found.")
        return 1

    # 全銘柄コードと既存の名称を取得
    codes = []
    names = {}
    for f in os.listdir(DATA_DIR):
        if f.endswith(".js"):
            code = f.replace(".js", "")
            codes.append(code)
            file_path = os.path.join(DATA_DIR, f)
            try:
                with open(file_path, "r", encoding="utf-8") as fp:
                    m = re.search(r'"name"\s*:\s*("(?:[^"\\]|\\.)*")', fp.read(500))
                    # 過去の更新で "\\u0026" のまま残った文字も & に戻す
                    names[code] = json.loads(m.group(1)).replace("\\u0026", "&").replace("\\u0027", "'") if m else code
            except Exception:
                names[code] = code

    codes.sort()
    
    end_dt = datetime.now(JST).replace(tzinfo=None)
    start_dt = end_dt - timedelta(days=int(365.25 * YEARS))
    start_str = start_dt.strftime("%Y-%m-%d")

    failed_codes = []
    updated_count = 0
    total = len(codes)
    
    print(f"=== 全 {total} 銘柄の株価データ更新開始 (期間: {start_str} 〜 最新) ===")

    for i, code in enumerate(codes, 1):
        ticker_str = get_ticker_str(code)
        stock_name = names.get(code, code)
        print(f"[{i}/{total}] {code} ({stock_name} / {ticker_str})...", end=" ", flush=True)
        
        success = False
        last_error = ""

        # リトライ含め最大3回試行
        for attempt in range(3):
            try:
                ticker_obj = yf.Ticker(ticker_str)
                # endパラメータを指定しないことで最新の取引データ（当日分）まで取得
                df = ticker_obj.history(start=start_str, auto_adjust=True)
                
                if df is None or df.empty:
                    last_error = "Empty data"
                    time.sleep(1.0)
                    continue
                    
                df = df.sort_index()
                candles = []
                for date_idx, row in df.iterrows():
                    try:
                        o = float(row["Open"])
                        h = float(row["High"])
                        l = float(row["Low"])
                        c = float(row["Close"])
                        v = int(row.get("Volume", 0))
                    except Exception:
                        continue
                        
                    if any(x != x for x in [o, h, l, c]):
                        continue
                        
                    is_idx_or_us = code.startswith("INDEX_") or bool(re.match(r"^[A-Z-]+$", code))
                    decimals = (4 if c < 10 else 2) if is_idx_or_us else 1
                    candles.append({
                        "time": str(date_idx)[:10],
                        "open": round(o, decimals),
                        "high": round(max(o, h, l, c), decimals),
                        "low": round(min(o, h, l, c), decimals),
                        "close": round(c, decimals),
                        "volume": v,
                    })
                    
                if not candles:
                    last_error = "No valid candle data"
                    time.sleep(1.0)
                    continue

                latest_dt = datetime.strptime(candles[-1]["time"], "%Y-%m-%d")
                if (end_dt - latest_dt).days > STALE_DAYS:
                    last_error = f"Stale data (latest: {candles[-1]['time']})"
                    time.sleep(1.0)
                    continue

                if len(candles) < 100:
                    last_error = f"Insufficient candle data ({len(candles)} candles, latest: {candles[-1]['time']})"
                    time.sleep(1.0)
                    continue

                fix_split(code, candles)

                # データ更新
                output = {
                    "code": code,
                    "name": stock_name,
                    "ticker": ticker_str,
                    "fetched_at": datetime.now(JST).isoformat(),
                    "count": len(candles),
                    "candles": candles,
                }
                
                var_name = code.replace("-", "_").replace("=", "_").replace("^", "")
                file_path = os.path.join(DATA_DIR, f"{code}.js")
                body = json.dumps(output, ensure_ascii=False, indent=2)
                write_text(file_path, f"window.STOCK_DATA_{var_name} = {body};")
                    
                print(f"OK ({len(candles)} candles, 最新: {candles[-1]['time']})")
                updated_count += 1
                success = True
                break

            except Exception as e:
                last_error = str(e)
                time.sleep(1.5)

        if not success:
            print(f"FAILED ({last_error})")
            failed_codes.append((code, stock_name, last_error))

        if i % 15 == 0:
            time.sleep(0.5)

    print("\n" + "=" * 50)
    print(f"更新完了サマリー:")
    print(f"  総銘柄数: {total}")
    print(f"  更新成功: {updated_count}")
    print(f"  取得失敗（前回のデータを維持）: {len(failed_codes)}")
    
    if failed_codes:
        print("\n--- 取得できなかった銘柄（データは消していません） ---")
        for c, n, err in failed_codes:
            print(f"  {c} ({n}): {err}")
        print("\n上場廃止などで消したい場合だけ、銘柄を指定して実行してください:")
        print("  python update_all_stocks.py --delete コード [コード ...]")

    print("\n全ての処理が完了しました。")
    return 0 if updated_count else 1


if __name__ == "__main__":
    if len(sys.argv) > 1:
        if sys.argv[1] != "--delete" or len(sys.argv) < 3:
            sys.exit("使い方: python update_all_stocks.py [--delete コード ...]")
        delete_codes(sys.argv[2:])
    else:
        sys.exit(update_all())
