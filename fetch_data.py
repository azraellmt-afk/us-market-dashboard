import json
import re
import urllib.request
from datetime import datetime, timezone

import yfinance as yf


def fetch_url_text(url: str, headers: dict = None, timeout: int = 15):
  base_headers = {
      "User-Agent": (
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
          " (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
      ),
      "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
      "Accept-Language": "en-US,en;q=0.9",
  }
  if headers:
    base_headers.update(headers)
  req = urllib.request.Request(url, headers=base_headers)
  with urllib.request.urlopen(req, timeout=timeout) as resp:
    return resp.read().decode("utf-8", errors="ignore")


def fetch_fred_series(series_id: str):
  """抓取聯準會 FRED 公開 CSV 最新有效數值"""
  urls = [
      f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}",
      f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&vintage_date=9999-12-31",
  ]
  for url in urls:
    try:
      text = fetch_url_text(url, headers={"Referer": "https://fred.stlouisfed.org/"})
      lines = text.splitlines()
      valid = []
      for line in lines[1:]:
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2 and parts[1] not in ("", ".", "NaN", "None"):
          try:
            valid.append((parts[0], float(parts[1])))
          except ValueError:
            continue
      if valid:
        latest_date, latest_val = valid[-1]
        prev_val = valid[-2][1] if len(valid) >= 2 else latest_val
        return {
            "date": latest_date,
            "value": round(latest_val, 4),
            "change": round(latest_val - prev_val, 4),
        }
    except Exception as e:
      print(f"FRED {series_id} 嘗試失敗 ({url}): {e}")
  return None


def fetch_cnn_fear_greed():
  """抓取 CNN Fear & Greed 數據，含備援路徑"""
  endpoints = [
      "https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
      "https://production.dataviz.cnn.io/index/fearandgreed/graphdata/",
  ]
  sub_keys = [
      ("market_momentum_sp500", "市場動量"),
      ("stock_price_strength", "股價強度"),
      ("stock_price_breadth", "市場廣度"),
      ("put_call_options", "看跌看漲期權比"),
      ("junk_bond_demand", "垃圾債需求"),
      ("market_volatility_vix", "波動率"),
      ("safe_haven_demand", "避險需求"),
  ]
  for ep in endpoints:
    try:
      raw = fetch_url_text(
          ep,
          headers={
              "Referer": "https://www.cnn.com/markets/fear-and-greed",
              "Origin": "https://www.cnn.com",
              "Accept": "application/json, text/plain, */*",
          },
      )
      data = json.loads(raw)
      fg = data.get("fear_and_greed") or {}
      score = fg.get("score")
      if score is not None:
        components = []
        for key, label in sub_keys:
          item = data.get(key) or {}
          c_score = item.get("score")
          components.append({
              "label": label,
              "score": round(float(c_score), 1) if c_score is not None else None,
              "rating": item.get("rating", ""),
          })
        return {
            "score": round(float(score), 1),
            "rating": fg.get("rating", "N/A"),
            "components": components,
        }
    except Exception as e:
      print(f"CNN Fear & Greed 抓取失敗 ({ep}): {e}")

  # 備援：嘗試從 CNN 網頁內嵌 JSON 解析分數
  try:
    html = fetch_url_text(
        "https://www.cnn.com/markets/fear-and-greed",
        headers={"Referer": "https://www.cnn.com/"},
    )
    m = re.search(r'"fear_and_greed"\s*:\s*\{[^}]*"score"\s*:\s*([0-9.]+)[^}]*"rating"\s*:\s*"([^"]+)"', html)
    if m:
      return {
          "score": round(float(m.group(1)), 1),
          "rating": m.group(2),
          "components": [],
      }
  except Exception as e:
    print(f"CNN 網頁備援解析失敗: {e}")

  return None


def get_quote_info(ticker_obj, symbol: str):
  """安全取得單一標的現價、漲跌、PE、Forward PE、EPS 與 200 日均線狀態"""
  info = {}
  fast = {}
  if ticker_obj is not None:
    try:
      info = ticker_obj.info or {}
    except Exception:
      info = {}
    try:
      fast = dict(ticker_obj.fast_info) if getattr(ticker_obj, "fast_info", None) else {}
    except Exception:
      fast = {}

  hist = None
  if ticker_obj is not None:
    try:
      hist = ticker_obj.history(period="1y")
    except Exception:
      hist = None

  price = None
  prev_close = None
  change_pct = None
  ma200 = None
  above_ma200_pct = None

  if hist is not None and not hist.empty and "Close" in hist:
    closes = hist["Close"].dropna()
    if len(closes) >= 1:
      price = float(closes.iloc[-1])
    if len(closes) >= 2:
      prev_close = float(closes.iloc[-2])
      if prev_close != 0:
        change_pct = round((price - prev_close) / prev_close * 100, 2)
    if len(closes) >= 200:
      ma200 = float(closes.tail(200).mean())
      if ma200 != 0:
        above_ma200_pct = round((price - ma200) / ma200 * 100, 2)

  if price is None:
    price = (
        info.get("regularMarketPrice")
        or info.get("currentPrice")
        or fast.get("lastPrice")
        or fast.get("previousClose")
    )
  if change_pct is None and price is not None:
    ref_prev = prev_close or fast.get("previousClose") or info.get("regularMarketPreviousClose")
    if ref_prev and float(ref_prev) != 0:
      change_pct = round((float(price) - float(ref_prev)) / float(ref_prev) * 100, 2)

  trailing_pe = info.get("trailingPE")
  forward_pe = info.get("forwardPE")
  trailing_eps = info.get("trailingEps")
  forward_eps = info.get("forwardEps")

  implied_trailing_eps = (
      round(float(price) / float(trailing_pe), 2)
      if (price and trailing_pe and float(trailing_pe) > 0)
      else None
  )
  implied_forward_eps = (
      round(float(price) / float(forward_pe), 2)
      if (price and forward_pe and float(forward_pe) > 0)
      else None
  )

  return {
      "symbol": symbol,
      "name": info.get("shortName") or info.get("longName") or symbol,
      "price": round(float(price), 2) if price is not None else None,
      "change_pct": change_pct,
      "trailing_pe": round(float(trailing_pe), 2) if trailing_pe else None,
      "forward_pe": round(float(forward_pe), 2) if forward_pe else None,
      "trailing_eps": (
          round(float(trailing_eps), 2)
          if trailing_eps is not None
          else implied_trailing_eps
      ),
      "forward_eps": (
          round(float(forward_eps), 2)
          if forward_eps is not None
          else implied_forward_eps
      ),
      "ma200": round(float(ma200), 2) if ma200 is not None else None,
      "above_ma200_pct": above_ma200_pct,
  }


def fill_index_from_etf(index_obj: dict, etf_obj: dict):
  """若指數本身缺少 PE / Forward PE / EPS，從對應 ETF 補充"""
  if not etf_obj:
    return index_obj
  for k in ("trailing_pe", "forward_pe", "trailing_eps", "forward_eps"):
    if index_obj.get(k) is None and etf_obj.get(k) is not None:
      index_obj[k] = etf_obj[k]
  return index_obj


def main():
  symbols_core = [
      "^VIX",
      "^GSPC",
      "SPY",
      "^NDX",
      "QQQ",
      "^DJI",
      "DIA",
      "RSP",
      "GLD",
      "DX-Y.NYB",
      "^TNX",
      "^IRX",
  ]
  # 去重並維持順序
  watchlist_symbols = list(dict.fromkeys(["QQQM", "SCHD", "AXP", "JPM", "V", "UNH"]))

  combined_syms = list(dict.fromkeys(symbols_core + watchlist_symbols))
  all_tickers = yf.Tickers(" ".join(combined_syms))

  market_data = {}
  for sym in symbols_core:
    market_data[sym] = get_quote_info(all_tickers.tickers.get(sym), sym)

  # 以 SPY / QQQ 補充 ^GSPC / ^NDX 缺少的估值與 EPS
  fill_index_from_etf(market_data.get("^GSPC", {}), market_data.get("SPY", {}))
  fill_index_from_etf(market_data.get("^NDX", {}), market_data.get("QQQ", {}))

  watchlist_data = []
  for sym in watchlist_symbols:
    watchlist_data.append(get_quote_info(all_tickers.tickers.get(sym), sym))

  fred_data = {
      "tips_10y": fetch_fred_series("DFII10"),
      "ust_10y": fetch_fred_series("DGS10"),
      "ust_2y": fetch_fred_series("DGS2"),
      "ust_1y": fetch_fred_series("DGS1"),
      "hy_spread": fetch_fred_series("BAMLH0A0HYM2"),
      "fed_funds": fetch_fred_series("DFF"),
  }

  # 殖利率備援：若 FRED 暫時無資料，改用 Yahoo 公債殖利率指數
  y10 = (
      fred_data["ust_10y"]["value"]
      if (fred_data.get("ust_10y") and fred_data["ust_10y"].get("value") is not None)
      else market_data.get("^TNX", {}).get("price")
  )
  y2 = (
      fred_data["ust_2y"]["value"]
      if (fred_data.get("ust_2y") and fred_data["ust_2y"].get("value") is not None)
      else None
  )
  y1 = (
      fred_data["ust_1y"]["value"]
      if (fred_data.get("ust_1y") and fred_data["ust_1y"].get("value") is not None)
      else None
  )
  m1 = market_data.get("^IRX", {}).get("price")

  curve_10_2 = round(float(y10) - float(y2), 2) if (y10 is not None and y2 is not None) else None
  implied_path_bp = (
      round((float(m1) - float(y1)) * 100, 1) if (m1 is not None and y1 is not None) else None
  )

  sp_pe = market_data.get("^GSPC", {}).get("trailing_pe") or market_data.get("SPY", {}).get("trailing_pe")
  erp = (
      round((100.0 / float(sp_pe)) - float(y10), 2)
      if (sp_pe and float(sp_pe) > 0 and y10 is not None)
      else None
  )

  rsp_chg = market_data.get("RSP", {}).get("change_pct")
  spy_chg = market_data.get("SPY", {}).get("change_pct")
  rsp_vs_spy_1d = (
      round(float(rsp_chg) - float(spy_chg), 2)
      if (rsp_chg is not None and spy_chg is not None)
      else None
  )

  cnn_fg = fetch_cnn_fear_greed()

  payload = {
      "updated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
      "market": market_data,
      "fred": fred_data,
      "derived": {
          "curve_10_2": curve_10_2,
          "implied_path_bp": implied_path_bp,
          "erp": erp,
          "rsp_vs_spy_1d": rsp_vs_spy_1d,
          "shiller_cape": 35.7,
          "buffett_indicator": 234.0,
          "new_highs_52w": 83,
          "new_lows_52w": 626,
          "etf_net_flow_b": 40.9,
          "inst_allocation_pct": 71.9,
      },
      "cnn_fear_greed": cnn_fg,
      "watchlist": watchlist_data,
  }

  with open("data.json", "w", encoding="utf-8") as f:
    json.dump(payload, f, ensure_ascii=False, indent=2)
  print("已成功更新 data.json")


if __name__ == "__main__":
  main()
