"""Unit and end-to-end tests for HK-Stock-RS-Bot (Scheme C P0+P1+P2)."""

from datetime import date
import numpy as np
import pandas as pd

from main import normalize_hk_ticker, should_save_history
from screener.factors import (
    build_robust_sector_indices,
    classify_style_tag,
    compute_hk_intraday_vol_progress,
    compute_hk_trading_minutes_elapsed,
    compute_internal_breadth,
    compute_scheme_c_rs,
    count_ibd_distribution_days,
    get_regime_rs_weights,
)
from screener.fundamentals import (
    _parse_dividend_yield_pct,
    count_trading_days_between,
    score_fundamentals,
)
from screener.performance import calc_recent_buy_performance, save_current_history
from screener.risk import build_exit_alerts, compute_hybrid_stop, select_diversified_top_buy
from screener.thematic import annotate_second_order_beneficiaries, detect_hot_themes


def test_normalize_hk_ticker_and_lunch_curve():
    assert normalize_hk_ticker("SEHK: 5") == "0005.HK"
    assert normalize_hk_ticker("00700") == "0700.HK"
    assert normalize_hk_ticker("9988.HK") == "9988.HK"

    # Lunch break 12:00–13:00 stays flat at 150 active minutes (52%)
    assert compute_hk_trading_minutes_elapsed(12 * 60) == 150.0
    assert compute_hk_trading_minutes_elapsed(12 * 60 + 30) == 150.0
    assert compute_hk_trading_minutes_elapsed(13 * 60) == 150.0
    assert compute_hk_trading_minutes_elapsed(16 * 60) == 330.0

    p_open = compute_hk_intraday_vol_progress(9 * 60 + 40)
    p_lunch = compute_hk_intraday_vol_progress(12 * 60 + 15)
    p_close = compute_hk_intraday_vol_progress(16 * 60)
    assert 0.08 <= p_open <= 0.11
    assert abs(p_lunch - 0.52) < 1e-6
    assert p_close == 1.0


def test_hk_history_purge_and_session_guards(tmp_path):
    hist_file = tmp_path / "stock_history.json"
    empty = pd.DataFrame()
    run1 = pd.DataFrame([
        {"ticker": "0939.HK", "buy_rank": 1, "bucket": "buy", "rs_rating": 96, "price": 6.5, "stop_price": 6.2, "stop_pct": 4.6},
        {"ticker": "1398.HK", "buy_rank": 2, "bucket": "buy", "rs_rating": 93, "price": 5.2, "stop_price": 4.95, "stop_pct": 4.8},
    ])
    save_current_history(run1, empty, empty, trade_date="2026-12-31", history_file=str(hist_file))

    run2 = pd.DataFrame([
        {"ticker": "0939.HK", "buy_rank": 1, "bucket": "buy", "rs_rating": 96, "price": 6.55, "stop_price": 6.25, "stop_pct": 4.58},
        {"ticker": "0700.HK", "buy_rank": 2, "bucket": "buy", "rs_rating": 94, "price": 450.0, "stop_price": 420.0, "stop_pct": 6.67},
    ])
    updated = save_current_history(run2, empty, empty, trade_date="2026-12-31", history_file=str(hist_file))
    assert "1398.HK" not in updated
    assert set(updated.keys()) == {"0939.HK", "0700.HK"}

    assert should_save_history("收市定稿", False, False, False, is_github_actions=True) is True
    assert should_save_history("手動測試", False, False, False, is_github_actions=True) is False
    assert should_save_history("早市午休前", True, True, False, is_github_actions=True) is False


def test_hk_performance_20bps_and_gap_through_stop():
    dates = pd.bdate_range("2026-12-01", periods=12)
    open_s = [100.0] * 12
    high_s = [101.0] * 12
    low_s = [99.0] * 12
    close_s = [100.0] * 12
    # Overnight gap down to 88 on day+2 after entry (below 5% stop)
    open_s[3] = 88.0
    high_s[3] = 89.0
    low_s[3] = 87.0
    close_s[3] = 88.5

    open_df = pd.DataFrame({"^HSI": [20000.0] * 12, "0700.HK": open_s}, index=dates)
    high_df = pd.DataFrame({"^HSI": [20100.0] * 12, "0700.HK": high_s}, index=dates)
    low_df = pd.DataFrame({"^HSI": [19900.0] * 12, "0700.HK": low_s}, index=dates)
    close_df = pd.DataFrame({"^HSI": [20000.0] * 12, "0700.HK": close_s}, index=dates)

    prev_history = {
        "0700.HK": {
            "records": [{"date": dates[0].strftime("%Y-%m-%d"), "bucket": "buy", "rank": 1, "rs": 95, "price": 500.0, "stop_price": 475.0}]
        }
    }
    summary = calc_recent_buy_performance(prev_history, open_df, high_df, low_df, close_df, dates, dates[-1].strftime("%Y-%m-%d"))
    assert "20bps含印花稅" in summary
    assert "-12." in summary
    assert "損 100%" in summary


def test_hk_dividend_yield_parsing_and_regime_fundamentals():
    assert abs(_parse_dividend_yield_pct({"trailingAnnualDividendYield": 0.065}) - 6.5) < 1e-6
    assert abs(_parse_dividend_yield_pct({"dividendYield": 7.2}) - 7.2) < 1e-6
    assert abs(_parse_dividend_yield_pct({"dividendYield": 0.054}) - 5.4) < 1e-6

    # High-yield bank vs growth stock across bull vs caution regimes
    high_yield = {
        "rev_growth_pct": 3.0,
        "eps_growth_pct": 4.0,
        "roe_pct": 11.0,
        "fcf_margin_pct": 14.0,
        "fwd_pe": 5.5,
        "div_yield_pct": 7.0,
    }
    s_bull, _, sum_bull = score_fundamentals(high_yield, macro_mult=1.0)
    s_bear, _, _ = score_fundamentals(high_yield, macro_mult=0.5)
    assert "息7.0%" in sum_bull
    assert s_bear > s_bull  # High-yield compounder gains relative preference in caution/bear regime

    # Red flags never truncated
    bad = {
        "rev_growth_pct": -15.0,
        "eps_growth_pct": -30.0,
        "roe_pct": -10.0,
        "fcf_margin_pct": -20.0,
        "op_margin_pct": -22.0,
        "fwd_pe": 80.0,
        "div_yield_pct": 2.0,
        "eps_surprise_pct": -12.0,
    }
    s_bad, flags, sum_bad = score_fundamentals(bad, macro_mult=1.0)
    assert s_bad <= 4.0
    assert len(flags) >= 3
    assert "🚩" in sum_bad


def test_hk_bank_crowding_eliminated_by_corr_and_sector_caps():
    rng = np.random.default_rng(99)
    idx = pd.bdate_range("2026-09-01", periods=70)
    bank_factor = rng.normal(0.001, 0.010, 70)

    ret_df = pd.DataFrame({
        "0939.HK": bank_factor + rng.normal(0, 0.001, 70),
        "1398.HK": bank_factor + rng.normal(0, 0.001, 70),  # corr > 0.95 with 0939.HK
        "1288.HK": bank_factor + rng.normal(0, 0.001, 70),  # corr > 0.95 with 0939.HK
        "3968.HK": rng.normal(0.001, 0.015, 70),            # uncorrelated FIN #2
        "1299.HK": rng.normal(0.001, 0.015, 70),            # uncorrelated FIN #3
        "0388.HK": rng.normal(0.001, 0.015, 70),            # FIN #4 -> exceeds sector cap=3!
        "0700.HK": rng.normal(0.002, 0.018, 70),            # TECH
    }, index=idx)

    cands = [
        {"ticker": "0939.HK", "name": "建設銀行", "sector_name": "金融高息"},
        {"ticker": "1398.HK", "name": "工商銀行", "sector_name": "金融高息"},
        {"ticker": "1288.HK", "name": "農業銀行", "sector_name": "金融高息"},
        {"ticker": "3968.HK", "name": "招商銀行", "sector_name": "金融高息"},
        {"ticker": "1299.HK", "name": "友邦保險", "sector_name": "金融高息"},
        {"ticker": "0388.HK", "name": "香港交易所", "sector_name": "金融高息"},
        {"ticker": "0700.HK", "name": "騰訊控股", "sector_name": "科網平台"},
    ]
    selected, skipped = select_diversified_top_buy(cands, ret_df, top_n=6, max_corr=0.75, max_per_sector=3)
    sel_t = [r["ticker"] for r in selected]
    assert "0939.HK" in sel_t
    assert "1398.HK" not in sel_t and "1288.HK" not in sel_t  # Correlation clones blocked
    assert "0388.HK" not in sel_t  # 4th FIN blocked by max_per_sector=3
    assert "0700.HK" in sel_t
    assert len(skipped) == 3


def test_hk_end_to_end_pipeline_and_embeds(monkeypatch):
    import main as app
    from screener.thematic import THEMATIC_VALUE_CHAIN

    rng = np.random.default_rng(2026)
    n_days = 270
    dates = pd.bdate_range("2025-12-01", periods=n_days)

    hsi_r = rng.normal(0.0004, 0.010, n_days)
    hsi_c = 20000.0 * np.cumprod(1.0 + hsi_r)

    close_map = {
        "^HSI": hsi_c,
        "2800.HK": 20.0 * np.cumprod(1.0 + hsi_r),
        "3033.HK": 4.5 * np.cumprod(1.0 + hsi_r * 1.3 + 0.0003),
        "2828.HK": 72.0 * np.cumprod(1.0 + hsi_r * 1.05 + 0.0001),
        "CNY=X": np.linspace(7.25, 7.12, n_days),  # RMB strengthening (healthy)
    }

    universe = []
    sector_map = {}
    name_map = {}

    def _add(sym, drift, vol, base_r=None, ext_boost=1.0):
        meta = THEMATIC_VALUE_CHAIN.get(sym, {"name": sym, "sector_code": "IND"})
        universe.append(sym)
        sector_map[sym] = meta["sector_code"]
        name_map[sym] = meta["name"]
        r = base_r if base_r is not None else (1.0 * hsi_r + drift + rng.normal(0.0, vol, n_days))
        c = 50.0 * np.cumprod(1.0 + r)
        c[-1] = c[-2] * ext_boost
        close_map[sym] = c

    # Correlated Big-4 banks
    bank_r = 0.55 * hsi_r + 0.0018 + rng.normal(0.0, 0.007, n_days)
    for bsym in ("0939.HK", "1398.HK", "1288.HK", "3988.HK"):
        _add(bsym, 0.0018, 0.007, base_r=bank_r + rng.normal(0.0, 0.001, n_days))

    # Diverse HK leaders across TECH / SEMI / PHARMA / CONS / RES / IND
    for sym in ("0700.HK", "9988.HK", "1810.HK", "0522.HK", "6160.HK", "1801.HK", "9992.HK", "0300.HK", "2899.HK", "1919.HK"):
        _add(sym, 0.0022, 0.015)

    # Extended chip leaders -> triggers hot theme '國產晶片' -> 0522.HK gets 🔗二階受惠!
    _add("0981.HK", 0.0028, 0.016, ext_boost=1.18)
    _add("1347.HK", 0.0027, 0.016, ext_boost=1.16)

    # Background stocks
    bg_syms = [s for s in THEMATIC_VALUE_CHAIN if s not in close_map][:30]
    for i, sym in enumerate(bg_syms):
        _add(sym, rng.uniform(-0.0012, 0.0009), 0.015)

    close_df = pd.DataFrame(close_map, index=dates)
    open_df = close_df.shift(1).bfill() * 0.998
    high_df = np.maximum(open_df, close_df) * 1.012
    low_df = np.minimum(open_df, close_df) * 0.988
    vol_df = pd.DataFrame(
        {col: rng.uniform(5_000_000, 12_000_000, n_days) for col in close_df.columns},
        index=dates,
    )

    monkeypatch.setattr(app, "fetch_hk_stock_universe", lambda: (universe, sector_map, name_map))
    monkeypatch.setattr(app, "download_ohlcv_in_batches", lambda *a, **kw: (open_df, close_df, high_df, low_df, vol_df))

    def _fake_funds(tickers, macro_mult=1.0):
        return {
            t: {
                "ticker": t,
                "earnings_note": "🚨業績剩2交易日(01/03)" if t == "1919.HK" else "",
                "earnings_warn": t == "1919.HK",
                "earnings_trading_days": 2 if t == "1919.HK" else 40,
                "earnings_demote": t == "1919.HK",
                "fund_score": 15.5,
                "fund_summary": "營收+18% · ROE 17% · PE 12x · 息5.4%",
                "fund_red_flags": [],
            }
            for t in tickers
        }

    monkeypatch.setattr(app, "fetch_fundamentals_batch", _fake_funds)

    res = app.run_stock_screener(prev_history={}, session_label="收市定稿", skip_fundamentals=False)
    (
        buy_df, watch_df, early_df, macro_header, macro_risk, trade_date,
        funnel_stats, intraday_meta, perf_summary, exit_alerts, retention_cutoff_date,
    ) = res

    assert not buy_df.empty
    assert "1919.HK" not in set(buy_df["ticker"])  # Demoted for earnings
    # At most 1 of the 4 correlated state banks can enter Top 10 buy!
    banks_in_buy = set(buy_df["ticker"]) & {"0939.HK", "1398.HK", "1288.HK", "3988.HK"}
    assert len(banks_in_buy) <= 1
    assert "方案C自適應" in macro_header
    assert "內部廣度" in macro_header
    assert "人幣平穩" in macro_header

    embeds = app.build_all_embeds(
        buy_df, watch_df, early_df, macro_header, macro_risk, trade_date,
        funnel_stats, {}, intraday_meta, perf_summary, exit_alerts=exit_alerts,
    )
    assert len(embeds) >= 3
    for label, emb in embeds:
        assert len(emb["description"]) <= 4096, f"{label} exceeded 4096 limit"
    app.send_to_discord(embeds, dry_run=True)
