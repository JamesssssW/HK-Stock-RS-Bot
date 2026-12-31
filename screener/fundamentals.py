"""P2 HK Multi-Factor Fundamental, High-Yield Dividend, PEAD Earnings Surprise & Red-Flag Module.

Tailored for Hong Kong equities:
  - Uses Asia/Hong_Kong timezone + trading days countdown for earnings demotion
  - Incorporates HK-critical Dividend Yield (股息率) & P/B valuation alongside Growth/ROE/FCF/PEAD
  - Regime-adaptive: Full Bull emphasizes Growth + PEAD; Caution/Bear boosts High-Yield + Quality
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from zoneinfo import ZoneInfo
import time
import numpy as np
import pandas as pd
import yfinance as yf

from screener.config import (
    EARNINGS_DEMOTE_TRADING_DAYS,
    EARNINGS_WARN_TRADING_DAYS,
    FUNDAMENTAL_WORKERS,
)


def count_trading_days_between(start_d: date, end_d: date) -> int:
    """Count weekday trading days from start_d to end_d."""
    if end_d <= start_d:
        return 0
    return int(np.busday_count(start_d.isoformat(), end_d.isoformat()))


def _safe_float(val, default=None):
    try:
        if val is None or pd.isna(val):
            return default
        f = float(val)
        return f if np.isfinite(f) else default
    except Exception:
        return default


def _parse_dividend_yield_pct(info: dict) -> float | None:
    """Safely normalize Yahoo Finance HK dividend yield to percentage (0–25%).

    Handles yfinance version quirks where `trailingAnnualDividendYield` is decimal (0.062 -> 6.2%)
    while `dividendYield` in yfinance >= 0.2.55 may already be in percent (6.2 -> 6.2%).
    """
    tady = _safe_float(info.get('trailingAnnualDividendYield'))
    if tady is not None and 0.0 < tady <= 0.25:
        return tady * 100.0

    dy = _safe_float(info.get('dividendYield'))
    if dy is not None and dy > 0.0:
        pct = dy if dy > 0.35 else (dy * 100.0)
        if 0.0 < pct <= 25.0:
            return pct
    return None


def _parse_earnings_countdown(tk, today_hkt: date) -> tuple[str, bool, int | None, str | None]:
    """Return (display_note, is_warn, trading_days_left, next_date_str) in HKT trading days."""
    try:
        cal = tk.calendar
        earn_dates = []
        if isinstance(cal, dict):
            raw_ed = cal.get('Earnings Date')
            if isinstance(raw_ed, (list, tuple)):
                earn_dates = list(raw_ed)
            elif raw_ed is not None:
                earn_dates = [raw_ed]
        elif isinstance(cal, pd.DataFrame) and not cal.empty:
            if 'Earnings Date' in cal.index:
                earn_dates = list(cal.loc['Earnings Date'].values)

        valid_dates = []
        for ed in earn_dates:
            if isinstance(ed, datetime):
                d = ed.date()
            elif isinstance(ed, pd.Timestamp):
                d = ed.date()
            elif isinstance(ed, date):
                d = ed
            else:
                continue
            if d >= today_hkt:
                tdays = count_trading_days_between(today_hkt, d)
                valid_dates.append((tdays, d))

        if valid_dates:
            valid_dates.sort(key=lambda x: x[0])
            tdays_left, next_d = valid_dates[0]
            d_str = next_d.strftime('%m/%d')
            if tdays_left <= EARNINGS_WARN_TRADING_DAYS:
                return f"🚨業績剩{tdays_left}交易日({d_str})", True, tdays_left, next_d.isoformat()
            elif tdays_left <= 12:
                return f"📅業績 {d_str}", False, tdays_left, next_d.isoformat()
            return "", False, tdays_left, next_d.isoformat()
    except Exception:
        pass
    return "", False, None, None


def _parse_latest_pead_surprise(tk) -> float | None:
    """Extract latest EPS surprise % (Post-Earnings Announcement Drift)."""
    try:
        eh = tk.earnings_history
        if isinstance(eh, pd.DataFrame) and not eh.empty:
            col = next((c for c in eh.columns if 'surprise' in str(c).lower()), None)
            if col:
                vals = pd.to_numeric(eh[col], errors='coerce').dropna()
                if not vals.empty:
                    raw = float(vals.iloc[-1])
                    return raw * 100.0 if abs(raw) <= 3.0 else raw
    except Exception:
        pass
    return None


def score_fundamentals(metrics: dict, macro_mult: float = 1.0) -> tuple[float, list[str], str]:
    """Convert HK fundamental, dividend yield, PEAD & valuation metrics into a 0–20 score.

    HK Scheme C Regime Adaptation:
      - Full Bull (1.0x): Emphasizes Revenue/EPS Growth + PEAD Beat (科網/創新藥/新消費 SEPA).
      - Caution/Bear (<= 0.75x): Boosts Quality (ROE/FCF) + High Dividend Yield (中特估/高息現金牛).
    """
    rev_g = metrics.get('rev_growth_pct')
    eps_g = metrics.get('eps_growth_pct')
    roe = metrics.get('roe_pct')
    fcf_m = metrics.get('fcf_margin_pct')
    op_m = metrics.get('op_margin_pct')
    fwd_pe = metrics.get('fwd_pe')
    pb = metrics.get('price_to_book')
    div_y = metrics.get('div_yield_pct')
    surprise = metrics.get('eps_surprise_pct')

    growth_pts = 0.0
    quality_pts = 0.0
    yield_val_pts = 0.0
    pead_pts = 0.0
    red_flags = []
    summary_parts = []

    # 1. Growth (CAN SLIM C & A)
    if rev_g is not None:
        summary_parts.append(f"營收{rev_g:+.0f}%")
        if rev_g >= 25.0:
            growth_pts += 3.5
        elif rev_g >= 15.0:
            growth_pts += 2.2
        elif rev_g >= 5.0:
            growth_pts += 0.8
        elif rev_g <= -8.0:
            growth_pts -= 2.5
            red_flags.append("營收萎縮")

    if eps_g is not None:
        summary_parts.append(f"盈利{eps_g:+.0f}%")
        if eps_g >= 30.0:
            growth_pts += 3.2
        elif eps_g >= 15.0:
            growth_pts += 1.8
        elif eps_g <= -20.0:
            growth_pts -= 2.0

    # 2. Quality (ROE & FCF)
    if roe is not None:
        if abs(roe) <= 200:
            summary_parts.append(f"ROE {roe:.0f}%")
        if roe >= 18.0:
            quality_pts += 2.5
        elif roe >= 10.0:
            quality_pts += 1.2
        elif roe < 0.0:
            quality_pts -= 1.8

    if fcf_m is not None:
        if fcf_m >= 12.0:
            quality_pts += 2.2
        elif fcf_m >= 4.0:
            quality_pts += 1.0
        elif fcf_m <= -15.0:
            quality_pts -= 2.0
            red_flags.append("負現金流")

    if op_m is not None and op_m <= -15.0:
        quality_pts -= 1.5
        if rev_g is not None and rev_g < 15.0:
            red_flags.append("深度虧損")

    # 3. HK Valuation & High Dividend Yield
    if fwd_pe is not None and 0 < fwd_pe < 250:
        summary_parts.append(f"PE {fwd_pe:.0f}x")
        if fwd_pe <= 14.0:
            yield_val_pts += 1.5
        elif fwd_pe >= 65.0 and (rev_g is None or rev_g < 25.0):
            yield_val_pts -= 1.5
            red_flags.append("估值偏貴")
    elif pb is not None and 0 < pb < 30:
        summary_parts.append(f"PB {pb:.1f}x")
        if pb <= 1.0:
            yield_val_pts += 0.8

    if div_y is not None and div_y >= 1.5:
        summary_parts.append(f"息{div_y:.1f}%")
        if div_y >= 6.0:
            yield_val_pts += 2.8
        elif div_y >= 4.0:
            yield_val_pts += 1.8
        elif div_y >= 2.5:
            yield_val_pts += 0.8

    # 4. PEAD Earnings Surprise
    if surprise is not None:
        if surprise >= 8.0:
            pead_pts += 3.0
            summary_parts.append(f"🔥Beat{surprise:+.0f}%")
        elif surprise >= 2.0:
            pead_pts += 1.5
            summary_parts.append(f"Beat{surprise:+.0f}%")
        elif surprise <= -5.0:
            pead_pts -= 2.5
            red_flags.append(f"業績Miss({surprise:+.0f}%)")

    # HK Regime-Adaptive Factor Weighting
    if macro_mult >= 0.99:
        raw_adj = (growth_pts * 1.20) + (quality_pts * 0.90) + (yield_val_pts * 0.70) + (pead_pts * 1.15)
    elif macro_mult >= 0.74:
        raw_adj = (growth_pts * 1.00) + (quality_pts * 1.05) + (yield_val_pts * 1.05) + (pead_pts * 1.00)
    else:
        raw_adj = (growth_pts * 0.75) + (quality_pts * 1.25) + (yield_val_pts * 1.40) + (pead_pts * 0.90)

    final_score = float(np.clip(10.0 + raw_adj, 0.0, 20.0))

    if red_flags:
        flag_str = f"🚩{'/'.join(red_flags[:2])}"
        summary_str = " · ".join(summary_parts[:4] + [flag_str])
    else:
        summary_str = " · ".join(summary_parts[:5])
    return final_score, red_flags, summary_str


def fetch_stock_fundamentals_and_earnings(ticker: str, today_hkt: date | None = None) -> dict:
    """Fetch HKT trading-day earnings countdown + multi-factor HK fundamentals for one candidate."""
    if today_hkt is None:
        today_hkt = datetime.now(ZoneInfo("Asia/Hong_Kong")).date()

    result = {
        'ticker': ticker,
        'earnings_note': '',
        'earnings_warn': False,
        'earnings_trading_days': None,
        'earnings_date': None,
        'rev_growth_pct': None,
        'eps_growth_pct': None,
        'roe_pct': None,
        'fcf_margin_pct': None,
        'op_margin_pct': None,
        'fwd_pe': None,
        'price_to_book': None,
        'div_yield_pct': None,
        'eps_surprise_pct': None,
    }

    try:
        tk = yf.Ticker(ticker)
        note, is_warn, tdays, edate = _parse_earnings_countdown(tk, today_hkt)
        result['earnings_note'] = note
        result['earnings_warn'] = is_warn
        result['earnings_trading_days'] = tdays
        result['earnings_date'] = edate

        info = tk.info or {}
        if isinstance(info, dict) and info:
            rg = _safe_float(info.get('revenueGrowth'))
            eg = _safe_float(info.get('earningsQuarterlyGrowth'))
            if eg is None:
                eg = _safe_float(info.get('earningsGrowth'))
            roe = _safe_float(info.get('returnOnEquity'))
            opm = _safe_float(info.get('operatingMargins'))
            fcf = _safe_float(info.get('freeCashflow'))
            tot_rev = _safe_float(info.get('totalRevenue'))
            fpe = _safe_float(info.get('forwardPE'))
            if fpe is None or fpe <= 0:
                fpe = _safe_float(info.get('trailingPE'))
            pb = _safe_float(info.get('priceToBook'))

            result['rev_growth_pct'] = rg * 100.0 if rg is not None else None
            result['eps_growth_pct'] = eg * 100.0 if eg is not None else None
            result['roe_pct'] = roe * 100.0 if roe is not None else None
            result['op_margin_pct'] = opm * 100.0 if opm is not None else None
            if fcf is not None and tot_rev is not None and tot_rev > 0:
                result['fcf_margin_pct'] = (fcf / tot_rev) * 100.0
            result['fwd_pe'] = fpe if (fpe is not None and fpe > 0) else None
            result['price_to_book'] = pb if (pb is not None and pb > 0) else None
            result['div_yield_pct'] = _parse_dividend_yield_pct(info)

        result['eps_surprise_pct'] = _parse_latest_pead_surprise(tk)
    except Exception:
        pass

    return result


def fetch_fundamentals_batch(
    tickers: list[str],
    macro_mult: float = 1.0,
    max_workers: int = FUNDAMENTAL_WORKERS,
) -> dict[str, dict]:
    """Fetch HK earnings + fundamentals concurrently for shortlisted candidates."""
    unique_tickers = list(dict.fromkeys(tickers))
    if not unique_tickers:
        return {}

    today_hkt = datetime.now(ZoneInfo("Asia/Hong_Kong")).date()
    cache = {}

    def _worker(sym: str) -> dict:
        data = fetch_stock_fundamentals_and_earnings(sym, today_hkt=today_hkt)
        time.sleep(0.08)
        return data

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(unique_tickers)))) as pool:
        future_map = {pool.submit(_worker, sym): sym for sym in unique_tickers}
        for fut in as_completed(future_map):
            sym = future_map[fut]
            try:
                data = fut.result()
            except Exception:
                data = {'ticker': sym, 'earnings_note': '', 'earnings_warn': False, 'earnings_trading_days': None}
            f_score, flags, summary = score_fundamentals(data, macro_mult=macro_mult)
            data['fund_score'] = f_score
            data['fund_red_flags'] = flags
            data['fund_summary'] = summary
            data['earnings_demote'] = (
                data.get('earnings_trading_days') is not None
                and data['earnings_trading_days'] <= EARNINGS_DEMOTE_TRADING_DAYS
            )
            cache[sym] = data

    return cache
