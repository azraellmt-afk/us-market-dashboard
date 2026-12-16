import json
import os
import urllib.request
from datetime import datetime, timezone

import yfinance as yf


def fetch_fred_series(series_id: str, limit: int = 5):
  """直接抓取聯準會 FRED 公開 CSV 最新數值"""
  url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
  req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
  try:
    with urllib.request.urlopen(req, timeout=15) as resp:
      lines = resp.read().decode("utf-8").splitlines()
    valid = []
    for line in lines[1:]:
      parts = line.strip().split(",")
      if len(parts) == 2 and parts[1] not in ("", ".", "NaN"):
        valid.append((parts[0], float(parts[1])))
    if not valid:
      return None
    latest_date, latest_val = valid[-1]
    prev_val = valid[-2][1] if len(valid) >= 2 else latest_val
    return {
        "date": latest_date,
        "value": latest_val,
        "change": round(latest_val - prev_val, 4),
    }
  except Exception as e:
    print(f"FRED {series_id} 抓取失敗: {e}")
    return None


def fetch_cnn_fear_greed():
  """抓取 CNN Fear & Greed 公開 JSON"""
  url = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata"
  headers = {
      "User-Agent": (
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
          " (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
      ),
      "Referer": "https://www.cnn.com/markets/fear-and-greed",
  }
  req = urllib.request.Request(url, headers=headers)
  try:
    with urllib.request.urlopen(req, timeout=15) as resp:
      data = json.loads(resp.read().decode("utf-8"))
    fg = data.get("fear_and_greed", {})
    sub_keys = [
        ("market_momentum_sp500", "市場動量"),
        ("stock_price_strength", "股價強度"),
        ("stock_price_breadth", "市場廣度"),
        ("put_call_options", "看跌看漲期權比"),
        ("junk_bond_demand", "垃圾債需求"),
        ("market_volatility_vix", "波動率"),
        ("safe_haven_demand", "避險需求"),
    ]
    components = []
    for key, label in sub_keys:
      item = data.get(key, {})
      score = item.get("score")
      components.append({
          "label": label,
          "score": round(float(score), 1) if score is not None else None,
          "rating": item.get("rating", ""),
      })
    return {
        "score": round(float(fg.get("score", 0)), 1),
        "rating": fg.get("rating", "N/A"),
        "components": components,
    }
  except Exception as e:
    print(f"CNN Fear & Greed 抓取失敗: {e}")
    return None


def get_quote_info(ticker_obj, symbol: str):
  """安全取得單一標的現價、漲跌、PE、Forward PE、EPS 與 200 日均線狀態"""
  info = {}
  try:
    info = ticker_obj.info or {}
  except Exception:
    info = {}

  hist = ticker_obj.history(period="1y")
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
    price = info.get("regularMarketPrice") or info.get("currentPrice")

  trailing_pe = info.get("trailingPE")
  forward_pe = info.get("forwardPE")
  trailing_eps = info.get("trailingEps")
  forward_eps = info.get("forwardEps")

  # 若 ETF 沒有直接提供 EPS，可用 價格 / PE 反推市場隱含 EPS
  implied_trailing_eps = (
      round(price / trailing_pe, 2)
      if (price and trailing_pe and trailing_pe > 0)
      else None
  )
  implied_forward_eps = (
      round(price / forward_pe, 2)
      if (price and forward_pe and forward_pe > 0)
      else None
  )

  return {
      "symbol": symbol,
      "name": info.get("shortName") or info.get("longName") or symbol,
      "price": round(price, 2) if price is not None else None,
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
      "ma200": round(ma200, 2) if ma200 is not None else None,
      "above_ma200_pct": above_ma200_pct,
  }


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
  watchlist_symbols = ["QQQM", "SCHD", "AXP", "JPM", "V", "UNH"]

  all_tickers = yf.Tickers(" ".join(list(dict.fromkeys(symbols_core + watchlist_symbols))))

  market_data = {}
  for sym in symbols_core:
    market_data[sym] = get_quote_info(all_tickers.tickers.get(sym), sym)

  watchlist_data = []
  for sym in watchlist_symbols:
    watchlist_data.append(get_quote_info(all_tickers.tickers.get(sym), sym))

  # FRED 宏觀指標：
  # DFII10: 10年期 TIPS 實質利率
  # DGS10: 10年期美債殖利率
  # DGS2: 2年期美債殖利率
  # DGS1: 1年期美債殖利率
  # BAMLH0A0HYM2: ICE BofA 高收益債期權調整利差
  # DFF: 聯邦基金有效利率
  fred_data = {
      "tips_10y": fetch_fred_series("DFII10"),
      "ust_10y": fetch_fred_series("DGS10"),
      "ust_2y": fetch_fred_series("DGS2"),
      "ust_1y": fetch_fred_series("DGS1"),
      "hy_spread": fetch_fred_series("BAMLH0A0HYM2"),
      "fed_funds": fetch_fred_series("DFF"),
  }

  # 計算殖利率曲線利差 (10Y - 2Y) 與 1M-1Y 隱含利率路徑 (bp)
  y10 = market_data.get("^TNX", {}).get("price") or (
      fred_data["ust_10y"]["value"] if fred_data.get("ust_10y") else None
  )
  y2 = fred_data["ust_2y"]["value"] if fred_data.get("ust_2y") else None
  y1 = fred_data["ust_1y"]["value"] if fred_data.get("ust_1y") else None
  m1 = market_data.get("^IRX", {}).get("price")

  curve_10_2 = round(y10 - y2, 2) if (y10 is not None and y2 is not None) else None
  implied_path_bp = (
      round((m1 - y1) * 100, 1) if (m1 is not None and y1 is not None) else None
  )

  # 計算股債利差 ERP = (100 / 標普PE) - 10Y美債殖利率
  sp_pe = market_data.get("^GSPC", {}).get("trailing_pe") or market_data.get(
      "SPY", {}
  ).get("trailing_pe")
  erp = (
      round((100.0 / sp_pe) - y10, 2)
      if (sp_pe and sp_pe > 0 and y10 is not None)
      else None
  )

  # 計算等權 vs 市值加權差 (RSP vs SPY 1年表現差)
  rsp_chg = market_data.get("RSP", {}).get("change_pct")
  spy_chg = market_data.get("SPY", {}).get("change_pct")
  rsp_vs_spy_1d = (
      round(rsp_chg - spy_chg, 2)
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
          # 席勒 CAPE、巴菲特指標、52週新高/新低家數與 ETF 資金流若無免費即時 API，可在此填入最新基準值或由後續爬蟲擴充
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
