import io
import time
from pathlib import Path
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
import yfinance as yf

st.set_page_config(
    page_title="NSE Dynamic Swing Scanner",
    page_icon="📈",
    layout="wide",
)

CACHE_DIR = Path(".scanner_cache")
CACHE_DIR.mkdir(exist_ok=True)

INDEX_CSV_URLS: dict[str, str] = {
    "Nifty 500": "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
    "Nifty 200": "https://www.niftyindices.com/IndexConstituent/ind_nifty200list.csv",
    "Nifty 100": "https://www.niftyindices.com/IndexConstituent/ind_nifty100list.csv",
    "Nifty 50": "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv",
}

FALLBACK_WATCHLIST: dict[str, str] = {
    "RELIANCE.NS": "Energy",
    "TCS.NS": "IT",
    "HDFCBANK.NS": "Banking",
    "ICICIBANK.NS": "Banking",
    "INFY.NS": "IT",
    "BHARTIARTL.NS": "Telecom",
    "SBIN.NS": "Banking",
    "LT.NS": "Capital Goods",
    "ITC.NS": "FMCG",
    "SUNPHARMA.NS": "Pharma",
    "M&M.NS": "Auto",
    "TATASTEEL.NS": "Metals",
}

COLUMN_GUIDES: list[dict[str, str]] = [
    {
        "Column": "Ticker",
        "Category": "Identification",
        "What It Indicates": "NSE trading symbol (without the .NS suffix used by Yahoo Finance).",
        "How to Read It": "Cross-check corporate actions, earnings dates, or circuit limits before placing orders.",
        "Learn More": "https://www.nseindia.com/",
        "Link Label": "NSE India",
    },
    {
        "Column": "Sector",
        "Category": "Identification",
        "What It Indicates": "Industry/sector classification from the NSE index constituent file or uploaded CSV.",
        "How to Read It": "Avoid stacking 4–5 open swing trades in the same sector so one macro shock doesn't hit all positions.",
        "Learn More": "https://www.niftyindices.com/",
        "Link Label": "Nifty Indices",
    },
    {
        "Column": "Signal Score",
        "Category": "Ranking",
        "What It Indicates": "Composite 0–100 score combining trend alignment, pullback/breakout proximity, RSI sweet spot, 3M momentum, and volume.",
        "How to Read It": "Prefer 65+ for A-grade setups; treat 40–60 as watch-only and <40 as weak/counter-trend.",
        "Learn More": "https://www.bitbase.com/academy/sma-vs-ema",
        "Link Label": "Moving Averages Guide",
    },
    {
        "Column": "Current Price (₹)",
        "Category": "Execution",
        "What It Indicates": "Latest adjusted daily closing price from yfinance.",
        "How to Read It": "Use as your reference anchor; compare against live order-book LTP at market open.",
        "Learn More": "https://www.nseindia.com/",
        "Link Label": "NSE Market Data",
    },
    {
        "Column": "Suggested Buy Zone (₹)",
        "Category": "Execution",
        "What It Indicates": "Indicative entry band around 20 EMA (pullbacks), breakout level, or bounce zone.",
        "How to Read It": "If spot is already above the band, wait for a retest rather than chasing green candles.",
        "Learn More": "https://www.bitbase.com/academy/sma-vs-ema",
        "Link Label": "EMA vs SMA",
    },
    {
        "Column": "Target Sell Price (₹)",
        "Category": "Exits",
        "What It Indicates": "Volatility-based profit target: Entry + (Target ATR Multiplier × ATR 14).",
        "How to Read It": "Consider partial booking near 1.5x–2.0x ATR if momentum stalls before the full target.",
        "Learn More": "https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/atr",
        "Link Label": "Fidelity ATR Guide",
    },
    {
        "Column": "Stop-Loss Price (₹)",
        "Category": "Risk",
        "What It Indicates": "Invalidation level: Entry − (Stop-Loss ATR Multiplier × ATR 14).",
        "How to Read It": "Adapts to each stock's noise level better than a flat percentage stop.",
        "Learn More": "https://groww.in/blog/average-true-range-atr",
        "Link Label": "Groww ATR Guide",
    },
    {
        "Column": "Expected Profit (%)",
        "Category": "Exits",
        "What It Indicates": "Percentage gain from reference entry to Target Sell Price.",
        "How to Read It": "Compare against brokerage, STT, stamp duty, and exchange charges so net payoff stays worthwhile.",
        "Learn More": "https://groww.in/blog/average-true-range-atr",
        "Link Label": "ATR Targets",
    },
    {
        "Column": "R:R Ratio",
        "Category": "Risk",
        "What It Indicates": "Reward-to-risk multiple: (Target − Entry) ÷ (Entry − Stop-Loss).",
        "How to Read It": "2.0x or higher gives positive expectancy even with a moderate win rate.",
        "Learn More": "https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/atr",
        "Link Label": "Risk & ATR",
    },
    {
        "Column": "3M Return (%)",
        "Category": "Trend",
        "What It Indicates": "Price return over the past ~63 trading days.",
        "How to Read It": "Positive 3M return confirms leadership; deeply negative values often signal catching a falling knife.",
        "Learn More": "https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/RSI",
        "Link Label": "Momentum Basics",
    },
    {
        "Column": "Turnover (₹Cr)",
        "Category": "Liquidity",
        "What It Indicates": "20-day average daily traded value (Price × Volume) in crores of rupees.",
        "How to Read It": "Higher turnover (₹25Cr+) reduces slippage and bid-ask spread friction.",
        "Learn More": "https://www.nseindia.com/",
        "Link Label": "NSE Liquidity",
    },
    {
        "Column": "Suggested Qty",
        "Category": "Risk",
        "What It Indicates": "Share count sized so a full stop-loss hit equals your configured Risk % of capital.",
        "How to Read It": "Verify total capital required (Qty × Price) fits within your margin/cash balance.",
        "Learn More": "https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/atr",
        "Link Label": "Position Sizing",
    },
    {
        "Column": "Estimated Hold Duration",
        "Category": "Exits",
        "What It Indicates": "Rough holding window derived by dividing target distance by daily ATR (14).",
        "How to Read It": "Actual hold times expand or contract with earnings, sector rotation, and Nifty trend.",
        "Learn More": "https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/atr",
        "Link Label": "Volatility Cycles",
    },
    {
        "Column": "RSI (14)",
        "Category": "Momentum",
        "What It Indicates": "Wilder 14-day Relative Strength Index (0–100) measuring speed/magnitude of recent moves.",
        "How to Read It": "40–58 often marks healthy uptrend pullbacks; >70 can be overbought, <30 oversold.",
        "Learn More": "https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/RSI",
        "Link Label": "Fidelity RSI Guide",
    },
    {
        "Column": "Vol Ratio",
        "Category": "Liquidity",
        "What It Indicates": "Latest session volume divided by its 20-day average volume.",
        "How to Read It": "1.2x–2.5x supports participation; extreme spikes (>5x) warrant checking news, earnings, or block deals.",
        "Learn More": "https://groww.in/blog/average-true-range-atr",
        "Link Label": "Volume & Volatility",
    },
    {
        "Column": "Setup Reason",
        "Category": "Ranking",
        "What It Indicates": "Concise text summary of the momentum, RSI, and moving-average context behind the row.",
        "How to Read It": "Always confirm visually on the 6-month candlestick chart before entering.",
        "Learn More": "https://www.bitbase.com/academy/sma-vs-ema",
        "Link Label": "Chart Context",
    },
]


# ---------------------------------------------------------------------------
# 1. Dynamic Universe Loader (Remote Index CSV -> Disk Cache -> Upload/Fallback)
# ---------------------------------------------------------------------------
@st.cache_data(ttl=86400, show_spinner="Fetching NSE index constituents...")
def load_index_universe(index_name: str) -> tuple[dict[str, str], str]:
    cache_file = CACHE_DIR / f"{index_name.lower().replace(' ', '_')}.csv"
    url = INDEX_CSV_URLS.get(index_name)

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/csv,application/xhtml+xml,*/*",
        "Referer": "https://www.niftyindices.com/",
    }

    if url:
        try:
            resp = requests.get(url, headers=headers, timeout=15)
            resp.raise_for_status()
            df = pd.read_csv(io.StringIO(resp.text))
            sym_col = next((c for c in df.columns if "symbol" in c.lower()), None)
            sec_col = next(
                (c for c in df.columns if "industry" in c.lower() or "sector" in c.lower()),
                None,
            )
            if sym_col:
                out: dict[str, str] = {}
                for _, r in df.iterrows():
                    sym = str(r[sym_col]).strip().upper()
                    if not sym or sym == "NAN":
                        continue
                    ticker = sym if sym.endswith(".NS") else f"{sym}.NS"
                    sector = str(r[sec_col]).strip() if sec_col and pd.notna(r[sec_col]) else "NSE"
                    out[ticker] = sector
                if len(out) >= 10:
                    pd.DataFrame(
                        [{"Ticker": k, "Sector": v} for k, v in out.items()]
                    ).to_csv(cache_file, index=False)
                    return out, f"Live {index_name} ({len(out)} stocks)"
        except Exception:
            pass

    if cache_file.exists():
        try:
            cdf = pd.read_csv(cache_file)
            out = dict(zip(cdf["Ticker"].astype(str).str.strip(), cdf["Sector"].astype(str).str.strip()))
            if out:
                return out, f"Cached {index_name} ({len(out)} stocks)"
        except Exception:
            pass

    return FALLBACK_WATCHLIST.copy(), "Fallback subset (remote NSE CSV blocked/offline)"


# ---------------------------------------------------------------------------
# 2. Pure Pandas / NumPy Indicators
# ---------------------------------------------------------------------------
def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    close, high, low, volume = out["Close"], out["High"], out["Low"], out["Volume"]

    out["SMA_50"] = close.rolling(50, min_periods=50).mean()
    out["SMA_200"] = close.rolling(200, min_periods=200).mean()
    out["EMA_20"] = close.ewm(span=20, adjust=False).mean()

    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out["RSI_14"] = (100.0 - (100.0 / (1.0 + rs))).where(avg_loss != 0.0, 100.0)

    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    out["ATR_14"] = tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()

    out["VOL_AVG_20"] = volume.rolling(20, min_periods=10).mean()
    out["VOL_RATIO"] = volume / out["VOL_AVG_20"].replace(0.0, np.nan)
    out["TURNOVER_20D"] = (close * volume).rolling(20, min_periods=10).mean()
    out["HIGH_20"] = high.rolling(20, min_periods=20).max().shift(1)
    out["RET_3M"] = (close / close.shift(63) - 1.0) * 100.0
    return out


# ---------------------------------------------------------------------------
# 3. Chunked Market Data Fetcher
# ---------------------------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner="Scanning NSE universe in batches...")
def fetch_market_data_chunked(
    tickers: tuple[str, ...],
    batch_size: int = 60,
    pause_sec: float = 0.6,
) -> dict[str, pd.DataFrame]:
    data_map: dict[str, pd.DataFrame] = {}
    required = {"Open", "High", "Low", "Close", "Volume"}

    for i in range(0, len(tickers), batch_size):
        chunk = list(tickers[i : i + batch_size])
        try:
            raw = yf.download(
                tickers=chunk,
                period="1y",
                interval="1d",
                group_by="ticker",
                auto_adjust=True,
                threads=True,
                progress=False,
            )
        except Exception:
            time.sleep(pause_sec * 2)
            continue

        if raw is None or raw.empty:
            continue

        is_multi = isinstance(raw.columns, pd.MultiIndex)
        for t in chunk:
            try:
                if is_multi:
                    l0 = raw.columns.get_level_values(0)
                    l1 = raw.columns.get_level_values(1)
                    if t in l0:
                        sub = raw[t].copy()
                    elif t in l1:
                        sub = raw.xs(t, level=1, axis=1).copy()
                    else:
                        continue
                else:
                    sub = raw.copy()

                sub = sub.dropna(how="all")
                if not required.issubset(set(sub.columns)):
                    continue
                sub = sub[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
                if len(sub) < 60:
                    continue
                data_map[t] = compute_indicators(sub)
            except Exception:
                continue

        if i + batch_size < len(tickers):
            time.sleep(pause_sec)

    return data_map


# ---------------------------------------------------------------------------
# 4. Scoring & Trade Plan
# ---------------------------------------------------------------------------
def estimate_hold_duration(distance: float, atr: float) -> str:
    if atr <= 0 or np.isnan(atr) or distance <= 0:
        return "5–10 days"
    days = distance / atr
    lo = max(3, int(np.floor(days * 0.8)))
    hi = max(lo + 2, int(np.ceil(days * 1.4)))
    if hi <= 10:
        return f"{lo}–{hi} days"
    return f"{max(1, round(lo / 5))}–{max(2, round(hi / 5))} weeks ({lo}–{hi}d)"


def score_stock(
    ticker: str,
    sector: str,
    df: pd.DataFrame,
    strategy: str,
    rsi_min: float,
    rsi_max: float,
    min_vol_ratio: float,
    min_price: float,
    min_turnover_cr: float,
    require_200_sma: bool,
    target_mult: float,
    sl_mult: float,
    capital: float,
    risk_pct: float,
) -> dict | None:
    latest = df.iloc[-1]
    close = float(latest["Close"])
    turnover_cr = float(latest["TURNOVER_20D"]) / 1e7 if pd.notna(latest["TURNOVER_20D"]) else 0.0

    if close < min_price or turnover_cr < min_turnover_cr:
        return None

    ema20 = float(latest["EMA_20"]) if pd.notna(latest["EMA_20"]) else close
    sma50 = float(latest["SMA_50"]) if pd.notna(latest["SMA_50"]) else close
    sma200 = float(latest["SMA_200"]) if pd.notna(latest["SMA_200"]) else close
    rsi = float(latest["RSI_14"]) if pd.notna(latest["RSI_14"]) else 50.0
    atr = float(latest["ATR_14"]) if pd.notna(latest["ATR_14"]) and latest["ATR_14"] > 0 else close * 0.02
    vol_ratio = float(latest["VOL_RATIO"]) if pd.notna(latest["VOL_RATIO"]) else 1.0
    high_20 = float(latest["HIGH_20"]) if pd.notna(latest["HIGH_20"]) else close
    ret_3m = float(latest["RET_3M"]) if pd.notna(latest["RET_3M"]) else 0.0

    if vol_ratio < min_vol_ratio:
        return None

    if require_200_sma and strategy != "Oversold Bounce (RSI < 35)" and close < sma200:
        return None

    if strategy == "Pullback to 20 EMA":
        if not (rsi_min <= rsi <= rsi_max):
            return None
        ema_dist = abs(close - ema20) / max(ema20, 1e-6)
        trend_pts = (25 if close > sma200 else 0) + (10 if sma50 > sma200 else 0)
        setup_pts = max(0.0, 25.0 * (1.0 - min(ema_dist / 0.06, 1.0)))
        rsi_mid = (rsi_min + rsi_max) / 2.0
        rsi_span = max((rsi_max - rsi_min) / 2.0, 1.0)
        rsi_pts = max(0.0, 15.0 * (1.0 - abs(rsi - rsi_mid) / rsi_span))
        mom_pts = min(15.0, max(0.0, (ret_3m + 10.0) * 0.5))
        vol_pts = min(10.0, vol_ratio * 4.0)
        buy_zone = f"₹{min(close, ema20):.2f} – ₹{max(close, ema20):.2f}"
        reason = f"3M {ret_3m:+.1f}%, RSI {rsi:.1f}, near 20 EMA"
    elif strategy == "Momentum Breakout":
        if not (rsi_min <= rsi <= rsi_max):
            return None
        breakout = close / max(high_20, 1e-6)
        trend_pts = (20 if close > sma50 else 0) + (15 if sma50 > sma200 else 0)
        setup_pts = min(25.0, max(0.0, (breakout - 0.97) * 500.0))
        mom_pts = min(20.0, max(0.0, ret_3m * 0.6))
        vol_pts = min(15.0, vol_ratio * 6.0)
        rsi_pts = 5.0 if 50 <= rsi <= 75 else 2.0
        buy_zone = f"₹{close * 0.995:.2f} – ₹{close * 1.01:.2f}"
        reason = f"Vol {vol_ratio:.1f}x, 3M {ret_3m:+.1f}%, 20D breakout"
    else:
        if rsi > min(rsi_max, 45.0):
            return None
        trend_pts = 20.0 if close >= sma200 * 0.9 else 5.0
        setup_pts = min(40.0, max(0.0, (45.0 - rsi) * 2.0))
        mom_pts = min(15.0, max(0.0, (ret_3m + 20.0) * 0.3))
        vol_pts = min(15.0, vol_ratio * 6.0)
        rsi_pts = 10.0 if rsi < 35 else 5.0
        buy_zone = f"₹{close * 0.985:.2f} – ₹{close:.2f}"
        reason = f"Oversold RSI {rsi:.1f}, Vol {vol_ratio:.1f}x"

    score = int(round(min(100.0, max(0.0, trend_pts + setup_pts + rsi_pts + mom_pts + vol_pts))))
    sl = max(0.05, close - sl_mult * atr)
    target = close + target_mult * atr
    risk_ps = max(close - sl, 1e-4)
    reward_ps = max(target - close, 0.0)

    qty = int(np.floor((capital * (risk_pct / 100.0)) / risk_ps))

    return {
        "Ticker": ticker.replace(".NS", ""),
        "Full_Ticker": ticker,
        "Sector": sector,
        "Signal Score": score,
        "Current Price (₹)": round(close, 2),
        "Suggested Buy Zone (₹)": buy_zone,
        "Entry Ref (₹)": round(close, 2),
        "Target Sell Price (₹)": round(target, 2),
        "Stop-Loss Price (₹)": round(sl, 2),
        "Expected Profit (%)": round((reward_ps / close) * 100.0, 2),
        "R:R Ratio": round(reward_ps / risk_ps, 2),
        "3M Return (%)": round(ret_3m, 1),
        "Turnover (₹Cr)": round(turnover_cr, 1),
        "Suggested Qty": qty,
        "Estimated Hold Duration": estimate_hold_duration(reward_ps, atr),
        "RSI (14)": round(rsi, 1),
        "Vol Ratio": round(vol_ratio, 2),
        "Setup Reason": reason,
    }


def build_chart(ticker: str, sector: str, df: pd.DataFrame, row: pd.Series) -> go.Figure:
    sub = df.tail(126)
    fig = go.Figure()
    fig.add_trace(go.Candlestick(x=sub.index, open=sub["Open"], high=sub["High"], low=sub["Low"], close=sub["Close"], name=ticker))
    fig.add_trace(go.Scatter(x=sub.index, y=sub["EMA_20"], name="20 EMA", line=dict(color="#1f77b4", width=1.6)))
    fig.add_trace(go.Scatter(x=sub.index, y=sub["SMA_50"], name="50 SMA", line=dict(color="#ff9800", width=1.6)))
    fig.add_trace(go.Scatter(x=sub.index, y=sub["SMA_200"], name="200 SMA", line=dict(color="#9c27b0", width=1.6)))
    fig.add_hline(y=float(row["Entry Ref (₹)"]), line_dash="dash", line_color="#2196f3", annotation_text="Entry")
    fig.add_hline(y=float(row["Target Sell Price (₹)"]), line_dash="dash", line_color="#00c853", annotation_text="Target")
    fig.add_hline(y=float(row["Stop-Loss Price (₹)"]), line_dash="dash", line_color="#ff1744", annotation_text="Stop-Loss")
    fig.update_layout(title=f"{ticker} ({sector})", xaxis_rangeslider_visible=False, height=500, template="plotly_dark")
    return fig


def render_column_guide_page() -> None:
    st.title("Column Guide & Indicator Reference")
    st.caption("What every exported column means, how swing traders interpret it, and reference links.")

    categories = ["All"] + sorted({item["Category"] for item in COLUMN_GUIDES})
    selected_cat = st.selectbox("Filter by category", categories)
    search_q = st.text_input("Search column or indicator", placeholder="e.g., ATR, RSI, Turnover")

    filtered = [
        item for item in COLUMN_GUIDES
        if (selected_cat == "All" or item["Category"] == selected_cat)
        and (
            not search_q.strip()
            or search_q.lower() in item["Column"].lower()
            or search_q.lower() in item["What It Indicates"].lower()
        )
    ]

    summary_df = pd.DataFrame(
        [
            {
                "Column": g["Column"],
                "Category": g["Category"],
                "What It Indicates": g["What It Indicates"],
                "How to Read It": g["How to Read It"],
            }
            for g in filtered
        ]
    )
    st.dataframe(summary_df, use_container_width=True, hide_index=True)

    st.divider()
    for item in filtered:
        with st.expander(f"{item['Column']}  ·  {item['Category']}"):
            st.write