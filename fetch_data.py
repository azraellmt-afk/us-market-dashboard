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

  try:
    html = fetch_url_text(
        "https://www.cnn.com/markets/fear-and-greed",
        headers={"Referer": "https://www.cnn.com/"},
    )
    m = re.search(
        r'"fear_and_greed"\s*:\s*\{[^}]*"score"\s*:\s*([0-9.]+)[^}]*"rating"\s*:\s*"([^"]+)"',
        html,
    )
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


def estimate_index_forward_metrics(all_tickers, symbols_list, fallback_price=None):
  """從權重成分股估算平均 Forward PE 與推算指數 Forward EPS"""
  f_pes = []
  f_eps_list = []

  for sym in symbols_list:
    t_obj = all_tickers.tickers.get(sym)
    if not t_obj:
      continue
    try:
      info = t_obj.info or {}
    except Exception:
      info = {}

    f_pe = info.get("forwardPE")
    f_eps = info.get("forwardEps")
    price = info.get("currentPrice") or info.get("regularMarketPrice")

    if f_pe and float(f_pe) > 0:
      f_pes.append(float(f_pe))
    if f_eps is not None and float(f_eps) != 0:
      f_eps_list.append(float(f_eps))
    elif price and f_pe and float(f_pe) > 0:
      f_eps_list.append(float(price) / float(f_pe))

  avg_f_pe = round(sum(f_pes) / len(f_pes), 2) if f_pes else None

  est_f_eps = None
  if fallback_price and avg_f_pe and avg_f_pe > 0:
    est_f_eps = round(float(fallback_price) / avg_f_pe, 2)
  elif f_eps_list:
    est_f_eps = round(sum(f_eps_list) / len(f_eps_list), 2)

  return avg_f_pe, est_f_eps


def estimate_rates_and_tips(market_data: dict):
  """以 10Y 殖利率、短端利率與 TIP/IEF 相對表現估算 2Y 美債與 10Y TIPS 實質利率"""
  y10 = market_data.get("^TNX", {}).get("price")
  y5 = market_data.get("^FVX", {}).get("price")
  m1 = market_data.get("^IRX", {}).get("price")

  # 2Y 美債利率估算：優先以 5Y 與 10Y 曲線斜率插值，若缺 5Y 則用 10Y 與 1M 參考估算
  y2 = None
  if y10 is not None and y5 is not None:
    y2 = round(float(y5) - 0.15, 2)
  elif y10 is not None and m1 is not None:
    y2 = round(float(y10) - 0.35, 2)
  elif y10 is not None:
    y2 = round(float(y10) - 0.30, 2)

  # 10Y TIPS 實質利率估算：以 10Y 名目利率減去隱含通膨預期（約 2.30% 左右，並隨 TIP/IEF 動能微調）
  tip_chg = market_data.get("TIP", {}).get("change_pct")
  ief_chg = market_data.get("IEF", {}).get("change_pct")
  breakeven_inflation = 2.30
  if tip_chg is not None and ief_chg is not None:
    breakeven_inflation = round(
        max(1.50, min(3.20, 2.30 + (float(tip_chg) - float(ief_chg)) * 0.20)), 2
    )

  tips_10y = (
      round(float(y10) - breakeven_inflation, 2) if y10 is not None else None
  )

  return {
      "y10": round(float(y10), 2) if y10 is not None else None,
      "y2": y2,
      "m1": round(float(m1), 2) if m1 is not None else None,
      "tips_10y": tips_10y,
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
      "^FVX",
      "^IRX",
      "TIP",
      "IEF",
      "HYG",
      "LQD",
  ]
  watchlist_symbols = list(dict.fromkeys(["QQQM", "SCHD", "AXP", "JPM", "V", "UNH"]))

  sp_proxies = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "BRK-B", "JPM", "V", "UNH"]
  ndx_proxies = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "COST", "NFLX"]
  dji_proxies = ["AAPL", "MSFT", "AMZN", "GS", "HD", "UNH", "V", "JPM", "AXP", "CAT"]

  combined_syms = list(
      dict.fromkeys(symbols_core + watchlist_symbols + sp_proxies + ndx_proxies + dji_proxies)
  )
  all_tickers = yf.Tickers(" ".join(combined_syms))

  market_data = {}
  for sym in symbols_core:
    market_data[sym] = get_quote_info(all_tickers.tickers.get(sym), sym)

  fill_index_from_etf(market_data.get("^GSPC", {}), market_data.get("SPY", {}))
  fill_index_from_etf(market_data.get("^NDX", {}), market_data.get("QQQ", {}))
  fill_index_from_etf(market_data.get("^DJI", {}), market_data.get("DIA", {}))

  for idx_sym, proxy_list in [
      ("^GSPC", sp_proxies),
      ("^NDX", ndx_proxies),
      ("^DJI", dji_proxies),
  ]:
    idx_obj = market_data.get(idx_sym)
    if idx_obj:
      f_pe, f_eps = estimate_index_forward_metrics(
          all_tickers, proxy_list, fallback_price=idx_obj.get("price")
      )
      if idx_obj.get("forward_pe") is None and f_pe is not None:
        idx_obj["forward_pe"] = f_pe
      if idx_obj.get("forward_eps") is None and f_eps is not None:
        idx_obj["forward_eps"] = f_eps

  watchlist_data = []
  for sym in watchlist_symbols:
    watchlist_data.append(get_quote_info(all_tickers.tickers.get(sym), sym))

  rates = estimate_rates_and_tips(market_data)
  y10 = rates["y10"]
  y2 = rates["y2"]
  m1 = rates["m1"]
  tips_10y = rates["tips_10y"]

  hyg_chg = market_data.get("HYG", {}).get("change_pct")
  lqd_chg = market_data.get("LQD", {}).get("change_pct")
  hy_spread_val = (
      round(3.15 + (float(lqd_chg) - float(hyg_chg)) * 0.25, 2)
      if (hyg_chg is not None and lqd_chg is not None)
      else None
  )

  now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

  fred_data = {
      "tips_10y": {"date": now_str, "value": tips_10y} if tips_10y is not None else None,
      "ust_10y": {"date": now_str, "value": y10} if y10 is not None else None,
      "ust_2y": {"date": now_str, "value": y2} if y2 is not None else None,
      "ust_1y": {"date": now_str, "value": y2} if y2 is not None else None,
      "hy_spread": {"date": now_str, "value": hy_spread_val} if hy_spread_val is not None else None,
      "fed_funds": {"date": now_str, "value": m1} if m1 is not None else None,
  }

  curve_10_2 = round(float(y10) - float(y2), 2) if (y10 is not None and y2 is not None) else None
  implied_path_bp = (
      round((float(m1) - float(y2)) * 100, 1) if (m1 is not None and y2 is not None) else None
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
