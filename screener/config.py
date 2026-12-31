"""Central configuration for HK-Stock-RS-Bot (Scheme C: Minervini SEPA 70% + High-Sharpe Quality 30% + Regime-Adaptive).

Tailored specifically for Hong Kong equities:
- Benchmarks: ^HSI (price), 2800.HK (Tracker Fund for reliable volume/IBD distribution days), 3033.HK (HSTECH), 2828.HK (HSCEI)
- FX Macro Liquidity Proxy: CNY=X (USD/CNY depreciation headwind monitor)
- Realistic HK execution costs: 20 bps one-way (0.1% HK stamp duty + slippage/fees)
- HK lunch-break-aware empirical intraday U-curve (330 trading minutes)
- Stricter sector concentration cap (max 3 per sector) to eliminate Big-6 state-bank crowding
"""

# ==========================================
# Benchmarks & Macro Proxies
# ==========================================
BENCHMARK = '^HSI'                # 主基準：恒生指數
TRACKER_FUND_ETF = '2800.HK'      # 盈富基金（成交量可靠，用於 IBD 派發日與大市相對縮量基準）
HSTECH_BENCHMARK = '3033.HK'      # 科技風險偏好指標：南方恒生科技 ETF
HSCEI_BENCHMARK = '2828.HK'       # 中資寬度指標：恒生中國企業 ETF
USDCNY_FX_TICKER = 'CNY=X'        # 匯率流動性壓力：美元兌人民幣（突破 50MA 代表人民幣走弱逆風）

HISTORY_FILE = 'stock_history.json'
UNIVERSE_CACHE_FILE = 'universe_cache.json'
MIN_UNIVERSE_SIZE = 160           # Wikipedia 異常時的最低安全門檻（內建核心主題池已逾 180 檔）

# 下載防限流與回溯天數參數（465 日曆日 ≈ 15 個月，確保足 252+ 交易日）
DOWNLOAD_LOOKBACK_DAYS = 465
DOWNLOAD_BATCH_SIZE = 50
DOWNLOAD_BATCH_SLEEP = 1.0
MAX_RETRY_MISSING = 60

# ==========================================
# P1: 橫截面 Z-Score RS + 殘差動能 + 方案 C 大市自適應權重
# ==========================================
RS_WEIGHT_3M = 0.40               # 近 3 個月（63 日）對數超額回報 Z-Score
RS_WEIGHT_6M = 0.20               # 近 6 個月（126 日）
RS_WEIGHT_9M = 0.20               # 近 9 個月（189 日）
RS_WEIGHT_12M = 0.20              # 12-1M 經典動能（扣除近 21 日反轉噪音）

RESIDUAL_OLS_WINDOW = 252         # 特質殘差回歸視窗（1 年）
RESIDUAL_MOM_WINDOW = 126         # 殘差動能累積視窗（6 個月）
RESIDUAL_SKIP_DAYS = 5            # 剔除近 5 日微觀反轉雜訊
FIP_WINDOW = 126                  # Frog-in-the-Pan 趨勢連續性視窗
CLENOW_R2_WINDOW = 90             # Clenow 對數線性回歸平滑度視窗
ZSCORE_WINSOR_CLIP = 3.0          # 橫截面 Z-Score 去極值截斷 ±3σ

# 方案 C 港股大市自適應權重：(Price Momentum Z, Quality/Residual Trend Z)
REGIME_RS_BLEND = {
    1.00: (0.70, 0.30),  # 🟢 全多頭：偏向 Minervini SEPA（進攻科網、創新藥、半導體、新消費）
    0.75: (0.55, 0.45),  # 🟡 輕度警戒：攻守均衡
    0.50: (0.40, 0.60),  # 🟠 中度警戒：偏向高 Sharpe 殘差動能與高息現金牛
    0.25: (0.35, 0.65),  # 🔴 空頭警戒：高度重視抗跌平滑趨勢與高息防守
}

# ==========================================
# 基礎流動性與橫盤過濾門檻（港幣 HKD）
# ==========================================
MIN_PRICE = 2.0                   # 最低股價 HK$2.0（防仙股同時保留內銀／中特估）
MIN_AVG_DOLLAR_VOL = 50_000_000   # 20 日均成交額至少 5,000 萬港元（過濾低流動性老千股）
MIN_RS_RATING = 80
MAX_DIST_52W_HIGH_PCT = 20.0
MIN_ABOVE_52W_LOW_PCT = 25.0
MA_FILTER_MIN_RANGE_10D_PCT = 0.7
MA_FILTER_MIN_ATR_PCT = 0.8

# ==========================================
# 潛伏起漲／早期轉勢榜單（Embed 3/3）
# ==========================================
EARLY_RS_MIN = 45
EARLY_RS_MAX = 79
EARLY_BUY_MAX_EXT_ATR = 2.0       # ATR 標準化乖離上限（+2.0 ATR）
EARLY_BUY_MAX_EXT_PCT = 9.0       # 硬百分比上限
EARLY_MAX_DIST_HIGH_PCT = 45.0
EARLY_MIN_ABOVE_LOW_PCT = 10.0
EARLY_MIN_EXCESS_1M_PCT = 3.0
EARLY_EMA21_SLOPE_DAYS = 5
TOP_EARLY_COUNT = 10

# ==========================================
# P1: ATR 標準化買點、相對大市縮量 VCP、口袋支點與派發濾網
# ==========================================
BUY_ZONE_MIN_ATR = -0.50          # 距 EMA21 下限：-0.5 ATR
BUY_ZONE_MAX_ATR = 2.50           # 距 EMA21 上限：+2.5 ATR
BUY_ZONE_HARD_MAX_PCT = 12.0      # 防極端妖股硬百分比上限
BUY_ZONE_HARD_MIN_PCT = -2.5      # 跌穿 EMA21 硬下限
EMA21_PULLBACK_MAX_ATR = 0.80     # 回踩 EMA21 上限：+0.8 ATR

PULLBACK_MAX_DOWN_VOL = 1.0       # 縮量回調量比上限
PULLBACK_MIN_CLOSE_POS = 0.55     # 下影線支撐門檻
BREAKOUT_MIN_CLOSE_POS = 0.60     # 真突破收盤位置門檻（過濾高開低走墓碑線）
CHURNING_MAX_CLOSE_POS = 0.30     # 放量出貨／墓碑線收盤位置上限
CHURNING_MIN_REL_VOL = 1.50       # 放量出貨量比門檻

DIST_DAY_LOOKBACK = 3             # 檢查近 3 個已完成交易日有無機構派發日
DIST_DAY_ATR_MULT = 1.50          # ATR 標準化跌幅門檻：單日跌幅 <= -1.5 * ATR%
DIST_DAY_VOL_RATIO = 1.50         # 派發日量比門檻（相對前 20 日均量）
DIST_DAY_MAX_CLOSE_POS = 0.40     # 派發日收盤位於全日波幅 40% 以下

VCP_RANGE_RATIO_MAX = 0.80        # 5D 振幅 ÷ 20D 振幅 上限
VCP_REL_VOL_DRY_MAX = 0.85        # 相對大市 5D/20D 縮量比上限（剔除聖誕/春節假前假後縮量）
VCP_BBW_PCTILE_MAX = 0.35         # 20D 布林帶寬處於近 60 日最低 35% 分位
VCP_MAX_DIST_HIGH_PCT = 12.0      # 高位蓄勢：距 52 週高點 12% 以內
UD_VOL_RATIO_ACCUM = 1.25         # 50 日上漲/下跌成交額比 ≥ 1.25 視為機構吸籌

# ==========================================
# 真龍頭、換手緩衝與組合風控參數（港股專屬調校）
# ==========================================
RS_LINE_HIGH_TOLERANCE = 0.995
RS_BLUE_DOT_MIN_DIST = 2.0
HYSTERESIS_CONTINUITY_BONUS = 2.5  # 昨日主買榜留存緩衝

RISK_PER_TRADE_PCT = 1.0          # 單筆最大總資金虧損 1.0% (1R)
MAX_SINGLE_POS_PCT = 15.0         # 單股最大倉位上限 15%
ATR_PERIOD = 14
ATR_MULTIPLIER = 2.0              # 預設 2x ATR 止損
STOP_MIN_ATR_MULT = 1.2           # 結構止損最小寬度（1.2x ATR 防雜訊洗出）
STOP_MAX_ATR_MULT = 2.5           # 止損最大寬度上限

# P2: 港股組合去重保護（徹底根治六大內銀霸榜 Top 10 問題！）
CORR_LOOKBACK_DAYS = 60
MAX_PAIRWISE_CORR = 0.75          # Top 10 主買榜任兩股 60 日相關性上限
MAX_SECTOR_IN_TOP_BUY = 3         # Top 10 主買榜單一板塊上限 3 檔（防金融/內銀壟斷榜單）

# ==========================================
# 業績避雷、基本面抓取與歷史績效參數
# ==========================================
EARNINGS_DEMOTE_TRADING_DAYS = 5  # 業績倒數 ≤ 5 個「交易日」自動避雷
EARNINGS_WARN_TRADING_DAYS = 7    # 6–7 個交易日亮紅燈提醒
BUY_CANDIDATE_BUFFER = 22         # 預留充足候選供基本面、業績降級、相關性與板塊去重補位
EARLY_CANDIDATE_BUFFER = 12
WATCH_CANDIDATE_BUFFER = 6
FUNDAMENTAL_WORKERS = 4

HISTORY_RETENTION_TRADING_DAYS = 90  # 擴大至 90 交易日以支援 20D/60D 績效追蹤
PERF_TRACK_LOOKBACK_DAYS = 60
SLIPPAGE_BPS = 20.0                  # 港股單邊交易成本：0.1% 印花稅 + ~0.1% 滑點與佣金 = 20 bps
EXIT_MONITOR_LOOKBACK_DAYS = 15      # 近 15 日主買持倉止損／破 EMA21／+2R 止盈警示

DISCORD_EMBED_DESC_LIMIT = 3950
TOP_BUY_COUNT = 10
TOP_WATCH_COUNT = 10

# 港股盤中經驗累積成交量 U 型曲線（扣除 12:00–13:00 午休，總交易時間 330 分鐘）
# 09:30–12:00 (0..150m) + 13:00–16:00 (150..330m，尾市 U 盤競價量能明顯放大)
HK_INTRADAY_VOL_CURVE = [
    (0,   0.045),
    (10,  0.095),  # 09:40 HKT
    (30,  0.185),  # 10:00 HKT
    (60,  0.285),  # 10:30 HKT
    (130, 0.460),  # 11:40 HKT
    (150, 0.520),  # 12:00 HKT 午休前
    (190, 0.615),  # 13:40 HKT
    (240, 0.725),  # 14:30 HKT
    (270, 0.795),  # 15:00 HKT
    (300, 0.880),  # 15:30 HKT
    (330, 1.000),  # 16:00 HKT（含收市競價）
]

# 11 大港股板塊（以去極值中位數／截尾等權建立合成板塊指數）
HK_SECTORS = {
    'TECH':   '科網平台',
    'SEMI':   '半導體硬件',
    'AUTO':   '新能源車',
    'FIN':    '金融高息',
    'PHARMA': '創新藥醫療',
    'CONS':   '新消費家電',
    'RES':    '黃金有色',
    'ENERGY': '油氣電訊公用',
    'IND':    '工業航運',
    'PROP':   '地產物管',
    'GAME':   '澳門博彩',
}

SECTOR_QUAD_BONUS = {
    'Leading': 6.0,
    'Improving': 3.0,
    'Weakening': 0.0,
    'Lagging': -3.0,
}

QUADRANT_META = {
    'Leading': ('🟢', '領先'),
    'Improving': ('🔵', '改善'),
    'Weakening': ('🟡', '轉弱'),
    'Lagging': ('🔴', '落後'),
}

# 只有此類時段標籤才允許寫入正式收市歷史紀錄
OFFICIAL_HISTORY_SESSIONS = {'收市定稿'}
