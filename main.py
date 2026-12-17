import io
import os
import re
import sys
import json
import time
from datetime import datetime, date, timezone, timedelta
from zoneinfo import ZoneInfo
import requests
import yfinance as yf
import pandas as pd
import numpy as np

# ==========================================
# 1. 核心選股、RS 週期權重、買點型態、止跌濾網、真龍頭、潛伏起漲與風控參數（港股版）
# ==========================================
BENCHMARK = '^HSI'                # 主基準：恒生指數
HSTECH_BENCHMARK = '3033.HK'      # 科技風險偏好指標：南方恒生科技 ETF
HSCEI_BENCHMARK = '2828.HK'       # 中資寬度指標：恒生中國企業 ETF
HISTORY_FILE = 'stock_history.json'

# 下載防限流與回溯天數參數（465 日曆日 ≈ 15 個月，確保足 252 個交易日計 12M 回報）
DOWNLOAD_LOOKBACK_DAYS = 465      # 用 start 日期精準抓約 15 個月，避免 yfinance 拒收非標準 '15mo'
DOWNLOAD_BATCH_SIZE = 50          # 每批下載 50 檔
DOWNLOAD_BATCH_SLEEP = 1.0        # 每批間隔休眠秒數（如遇限流可調高至 1.2–1.5）
MAX_RETRY_MISSING = 60            # 失敗標的單線程補抓上限

# 經典 IBD 3M–12M RS 週期權重與 63 日下行波動率分母
RS_WEIGHT_3M = 0.40               # 近 3 個月（63 交易日）超額回報權重 40%
RS_WEIGHT_6M = 0.20               # 近 6 個月（126 交易日）超額回報權重 20%
RS_WEIGHT_9M = 0.20               # 近 9 個月（189 交易日）超額回報權重 20%
RS_WEIGHT_12M = 0.20              # 近 12 個月（252 交易日）超額回報權重 20%
RS_VOL_WINDOW = 63                # 使用近 63 日（1 季）下行波動率做風險調整（只罰下跌日）
RS_VOL_FLOOR_PCT = 1.2            # 下行波動率分母下限 1.2%（防低波公用股與橫盤股扭曲排名）

# 基礎篩選與橫盤過濾門檻（港幣 HKD）
MIN_PRICE = 2.0                   # 最低股價 HK$2.0（防仙股同時保留內銀／中特估等大型藍籌）
MIN_AVG_DOLLAR_VOL = 50_000_000   # 20 日均成交額至少 5,000 萬港元（過濾低流動性老千股）
MIN_RS_RATING = 80                # 主榜只推薦全市場 RS 80 分以上強勢股
MAX_DIST_52W_HIGH_PCT = 20.0      # 主榜距離 52 週高點唔超過 20%
MIN_ABOVE_52W_LOW_PCT = 25.0      # 主榜較 52 週低點已反彈至少 25%
MA_FILTER_MIN_RANGE_10D_PCT = 0.7 # 近 10 日平均日振幅至少 0.7%（過濾私有化／死水橫盤股）
MA_FILTER_MIN_ATR_PCT = 0.8       # 14 日 ATR 佔股價比例至少 0.8%

# 潛伏起漲／早期轉勢榜單參數（Embed 3/3：不限 50/200MA，捕捉低位剛轉強股）
EARLY_RS_MIN = 45                 # 潛伏名單最低 RS 評分（放寬至 45 捕捉底部剛轉勢股）
EARLY_RS_MAX = 79                 # 潛伏名單最高 RS 評分（銜接主榜 80+）
EARLY_BUY_MAX_EXT = 6.0           # 潛伏股買點乖離上限 +6%
EARLY_MAX_DIST_HIGH_PCT = 45.0    # 容許距 52 週高點 45% 內（涵蓋低於 50MA 早期轉勢）
EARLY_MIN_ABOVE_LOW_PCT = 10.0    # 較 52 週低點至少反彈 10%
EARLY_MIN_EXCESS_1M_PCT = 3.0     # 近 1 個月至少跑贏恒指 +3%
EARLY_EMA21_SLOPE_DAYS = 5        # EMA21 須轉平或向上（今日 ≥ 5 個交易日前）
TOP_EARLY_COUNT = 10              # 潛伏起漲名單顯示前 10 檔

# 防追高買點區間、VCP 縮量、EMA21 止跌與重度派發日濾網參數
BUY_ZONE_MIN_EXT = -1.0           # 收緊至只容許輕微跌穿 EMA21 1% 以內
BUY_ZONE_MAX_EXT = 8.0            # 距離 EMA21 8% 以內屬於安全可買區；超過 8% 撥入「乖離偏高觀察」
EMA21_PULLBACK_MAX_EXT = 2.5      # 回踩 EMA21 判定上限（-1.0% 至 +2.5%）
PULLBACK_MAX_DOWN_VOL = 1.0       # 下跌日量比上限（≤ 1.0x 代表縮量回調，唔放量下跌）
PULLBACK_MIN_CLOSE_POS = 0.55     # 下影線支撐門檻（收市價位於全日波幅 55% 以上）
DIST_DAY_LOOKBACK = 3             # 檢查近 3 個交易日有無重度機構派發日
DIST_DAY_DROP_PCT = -3.0          # 重度派發日單日跌幅門檻（≤ -3.0%）
DIST_DAY_VOL_RATIO = 1.5          # 重度派發日量比門檻（≥ 1.5x 20日均量）
VCP_RANGE_RATIO_MAX = 0.78        # 價窄：近 5 日平均振幅 ÷ 近 20 日平均振幅 上限
VCP_VOL_RATIO_MAX = 0.85          # 真縮量：近 5 日均量 ÷ 近 20 日均量 上限
VCP_MAX_DIST_HIGH_PCT = 10.0      # 高位蓄勢：距離 52 週高點 10% 以內

# 真龍頭強化參數（RS Line 52 週新高 + 個股跑贏所屬板塊等權合成指數）
RS_LINE_HIGH_TOLERANCE = 0.995    # RS Line 處於 52 週高點 99.5% 以上即視為創年高
RS_BLUE_DOT_MIN_DIST = 2.0        # 股價仍距年高 ≥ 2% 但 RS 線已創高（先行創高藍點）
RS_BLUE_DOT_BONUS = 5.0           # 🔵RS先行創高 加分
RS_NEW_HIGH_BONUS = 3.0           # ⚡RS創年高 加分
SECTOR_LEADER_BONUS = 3.0         # 👑近 1M & 3M 雙雙跑贏所屬板塊 加分
SECTOR_LAGGARD_PENALTY = -2.0     # 🐢近 1M & 3M 雙雙跑輸所屬板塊 扣分

# 單筆風險倉位、財報避雷、歷史追蹤與 Discord 防爆字參數
RISK_PER_TRADE_PCT = 1.0          # 每筆交易最大承受總資金虧損 1.0% (1R)
MAX_SINGLE_POS_PCT = 15.0         # 單隻個股最大倉位上限 15%
ATR_PERIOD = 14                   # 14 日 Wilder ATR
ATR_MULTIPLIER = 2.0              # 2 倍 ATR 止損
EARNINGS_DEMOTE_DAYS = 5          # 業績倒數 ≤ 5 天自動移入觀察榜避雷
EARNINGS_WARN_DAYS = 7            # 業績倒數 6–7 天保留原榜並亮紅燈提醒
EARNINGS_CANDIDATE_BUFFER = 8     # 預留候選補位數，確保降級後仍填滿 Top 10
HISTORY_RETENTION_TRADING_DAYS = 30  # 歷史紀錄保留近 30 個交易日內曾上榜標的
PERF_TRACK_LOOKBACK_DAYS = 20     # 績效摘要追蹤近 20 個交易日上榜主買股
DISCORD_EMBED_DESC_LIMIT = 3950   # 單則 Embed 超過 3950 字元自動按卡片邊界拆分
TOP_BUY_COUNT = 10                # 優先推薦買入前 10 檔
TOP_WATCH_COUNT = 10              # 強勢但乖離偏高觀察前 10 檔

# 11 大港股板塊（以板塊成分股建立「等權重合成指數」計算 RRG 輪動與個股板塊 Alpha）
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

# 板塊 RRG 象限對個股買點評分嘅 Top-Down 聯動加減分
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

# ==========================================
# 2. 港股核心主題股池：ticker -> (中文簡稱, 中文主題標籤, 所屬板塊代碼)
# 覆蓋恒生科技、恒指藍籌、國企指數及港股通熱門高流動性龍頭
# ==========================================
CUSTOM_HK_STOCKS = {
    # --- 1. 科網平台、AI 應用與互聯網醫療 (TECH) ---
    '0700.HK': ('騰訊控股',     '科網龍頭', 'TECH'),
    '9988.HK': ('阿里巴巴-W',   'AI電商',   'TECH'),
    '3690.HK': ('美團-W',       '本地生活', 'TECH'),
    '1810.HK': ('小米集團-W',   'AI生態鏈', 'TECH'),
    '9618.HK': ('京東集團-SW',  '電商物流', 'TECH'),
    '9999.HK': ('網易-S',       '遊戲科網', 'TECH'),
    '1024.HK': ('快手-W',       '短視頻AI', 'TECH'),
    '9888.HK': ('百度集團-SW',  'AI大模型', 'TECH'),
    '9961.HK': ('攜程集團-S',   '在線旅遊', 'TECH'),
    '9626.HK': ('嗶哩嗶哩-W',   'Z世代社區','TECH'),
    '0780.HK': ('同程旅行',     '在線旅遊', 'TECH'),
    '0268.HK': ('金蝶國際',     '企業SaaS', 'TECH'),
    '3888.HK': ('金山軟件',     'AI辦公',   'TECH'),
    '0772.HK': ('閱文集團',     'IP文娛',   'TECH'),
    '0020.HK': ('商湯-W',       'AI大模型', 'TECH'),
    '1357.HK': ('美圖公司',     'AI應用',   'TECH'),
    '1698.HK': ('騰訊音樂-SW',  '數字音樂', 'TECH'),
    '9899.HK': ('網易雲音樂',   '數字音樂', 'TECH'),
    '6618.HK': ('京東健康',     '互聯網醫療','TECH'),
    '0241.HK': ('阿里健康',     '互聯網醫療','TECH'),
    '1833.HK': ('平安好醫生',   '互聯網醫療','TECH'),
    '0992.HK': ('聯想集團',     'AI PC',    'TECH'),
    '6060.HK': ('眾安在綫',     '互聯網保險','TECH'),
    '2013.HK': ('微盟集團',     '企業SaaS', 'TECH'),
    '0763.HK': ('中興通訊',     '算力通信', 'TECH'),
    '1797.HK': ('東方甄選',     '直播電商', 'TECH'),
    '6608.HK': ('百融雲-W',     'AI金融',   'TECH'),
    '2400.HK': ('心動公司',     '遊戲平台', 'TECH'),

    # --- 2. 半導體、AI 硬件、光通信與機械人 (SEMI) ---
    '0981.HK': ('中芯國際',     '國產晶片', 'SEMI'),
    '1347.HK': ('華虹半導體',   '國產晶片', 'SEMI'),
    '0285.HK': ('比亞迪電子',   'AI硬件',   'SEMI'),
    '2382.HK': ('舜宇光學科技', '光學智駕', 'SEMI'),
    '2018.HK': ('瑞聲科技',     '聲學光學', 'SEMI'),
    '1415.HK': ('高偉電子',     '果鏈光學', 'SEMI'),
    '1478.HK': ('丘鈦科技',     '光學模組', 'SEMI'),
    '6088.HK': ('鴻騰精密',     'AI互連',   'SEMI'),
    '0522.HK': ('ASMPT',        '晶片封裝', 'SEMI'),
    '6869.HK': ('長飛光纖光纜', '光通信',   'SEMI'),
    '9698.HK': ('萬國數據-SW',  '數據中心', 'SEMI'),
    '3896.HK': ('金山雲',       'AI算力雲', 'SEMI'),
    '9880.HK': ('優必選',       '人形機械人','SEMI'),
    '9660.HK': ('地平線機器人', '智駕晶片', 'SEMI'),
    '2498.HK': ('速騰聚創',     '激光雷達', 'SEMI'),
    '2533.HK': ('黑芝麻智能',   '智駕晶片', 'SEMI'),
    '0303.HK': ('偉易達',       '電子製造', 'SEMI'),

    # --- 3. 新能源車與智能駕駛產業鏈 (AUTO) ---
    '1211.HK': ('比亞迪股份',   '新能源車', 'AUTO'),
    '2015.HK': ('理想汽車-W',   '新能源車', 'AUTO'),
    '9868.HK': ('小鵬汽車-W',   '智駕電車', 'AUTO'),
    '9866.HK': ('蔚來-SW',      '新能源車', 'AUTO'),
    '9863.HK': ('零跑汽車',     '新能源車', 'AUTO'),
    '0175.HK': ('吉利汽車',     '自主車企', 'AUTO'),
    '2333.HK': ('長城汽車',     '自主車企', 'AUTO'),
    '3606.HK': ('福耀玻璃',     '汽車玻璃', 'AUTO'),
    '1316.HK': ('耐世特',       '汽車線控', 'AUTO'),
    '1585.HK': ('雅迪控股',     '兩輪電動', 'AUTO'),
    '0881.HK': ('中升控股',     '汽車經銷', 'AUTO'),
    '0489.HK': ('東風集團股份', '傳統車企', 'AUTO'),

    # --- 4. 金融、內銀、內險與券商 (FIN) ---
    '0005.HK': ('滙豐控股',     '國際銀行', 'FIN'),
    '1299.HK': ('友邦保險',     '亞洲壽險', 'FIN'),
    '0388.HK': ('香港交易所',   '金融基建', 'FIN'),
    '0939.HK': ('建設銀行',     '中特估高息','FIN'),
    '1398.HK': ('工商銀行',     '中特估高息','FIN'),
    '3988.HK': ('中國銀行',     '中特估高息','FIN'),
    '1288.HK': ('農業銀行',     '中特估高息','FIN'),
    '3968.HK': ('招商銀行',     '零售內銀', 'FIN'),
    '1658.HK': ('郵儲銀行',     '中特估高息','FIN'),
    '3328.HK': ('交通銀行',     '中特估高息','FIN'),
    '2388.HK': ('中銀香港',     '本地銀行', 'FIN'),
    '2888.HK': ('渣打集團',     '國際銀行', 'FIN'),
    '0011.HK': ('恒生銀行',     '本地銀行', 'FIN'),
    '2318.HK': ('中國平安',     '綜合內險', 'FIN'),
    '2628.HK': ('中國人壽',     '大型內險', 'FIN'),
    '2328.HK': ('中國財險',     '高息財險', 'FIN'),
    '2601.HK': ('中國太保',     '大型內險', 'FIN'),
    '1336.HK': ('新華保險',     '彈性內險', 'FIN'),
    '0966.HK': ('中國太平',     '大型內險', 'FIN'),
    '6030.HK': ('中信証券',     '龍頭券商', 'FIN'),
    '3908.HK': ('中金公司',     '投行券商', 'FIN'),
    '6881.HK': ('中國銀河',     '中資券商', 'FIN'),
    '1776.HK': ('廣發證券',     '中資券商', 'FIN'),
    '6886.HK': ('華泰證券',     '中資券商', 'FIN'),
    '6837.HK': ('海通證券',     '中資券商', 'FIN'),
    '2611.HK': ('國泰君安',     '龍頭券商', 'FIN'),

    # --- 5. 創新藥、CXO 與醫療器械 (PHARMA) ---
    '6160.HK': ('百濟神州',     '出海創新藥','PHARMA'),
    '1801.HK': ('信達生物',     '創新藥龍頭','PHARMA'),
    '9926.HK': ('康方生物',     '雙抗創新藥','PHARMA'),
    '2269.HK': ('藥明生物',     'CXO龍頭',  'PHARMA'),
    '2359.HK': ('藥明康德',     'CXO龍頭',  'PHARMA'),
    '2268.HK': ('藥明合聯',     'ADC外包',  'PHARMA'),
    '1093.HK': ('石藥集團',     '大型製藥', 'PHARMA'),
    '1177.HK': ('中國生物製藥', '大型製藥', 'PHARMA'),
    '3692.HK': ('翰森製藥',     '創新製藥', 'PHARMA'),
    '6990.HK': ('科倫博泰生物', 'ADC創新藥','PHARMA'),
    '9688.HK': ('再鼎醫藥',     '創新藥',   'PHARMA'),
    '1877.HK': ('君實生物',     '創新藥',   'PHARMA'),
    '9995.HK': ('榮昌生物',     'ADC創新藥','PHARMA'),
    '1530.HK': ('三生製藥',     '生物製藥', 'PHARMA'),
    '2367.HK': ('巨子生物',     '醫美護膚', 'PHARMA'),
    '1099.HK': ('國藥控股',     '醫藥分銷', 'PHARMA'),
    '1066.HK': ('威高股份',     '醫療器械', 'PHARMA'),
    '3759.HK': ('康龍化成',     'CXO外包',  'PHARMA'),
    '2096.HK': ('先聲藥業',     '創新製藥', 'PHARMA'),

    # --- 6. 新消費、餐飲、運動與家電出海 (CONS) ---
    '9992.HK': ('泡泡瑪特',     '潮玩出海', 'CONS'),
    '6181.HK': ('老鋪黃金',     '古法黃金', 'CONS'),
    '9896.HK': ('名創優品',     'IP零售',   'CONS'),
    '2020.HK': ('安踏體育',     '運動服飾', 'CONS'),
    '2331.HK': ('李寧',         '運動服飾', 'CONS'),
    '1368.HK': ('特步國際',     '運動服飾', 'CONS'),
    '3998.HK': ('波司登',       '品牌服飾', 'CONS'),
    '2313.HK': ('申洲國際',     '服裝代工', 'CONS'),
    '9633.HK': ('農夫山泉',     '必選飲品', 'CONS'),
    '6862.HK': ('海底撈',       '連鎖餐飲', 'CONS'),
    '9987.HK': ('百勝中國',     '連鎖餐飲', 'CONS'),
    '0291.HK': ('華潤啤酒',     '啤酒龍頭', 'CONS'),
    '0168.HK': ('青島啤酒股份', '啤酒龍頭', 'CONS'),
    '2319.HK': ('蒙牛乳業',     '乳業龍頭', 'CONS'),
    '0322.HK': ('康師傅控股',   '食品飲料', 'CONS'),
    '0220.HK': ('統一企業中國', '食品飲料', 'CONS'),
    '6690.HK': ('海爾智家',     '家電出海', 'CONS'),
    '0300.HK': ('美的集團',     '家電出海', 'CONS'),
    '0921.HK': ('海信家電',     '家電出海', 'CONS'),
    '1070.HK': ('TCL電子',      '智能顯示', 'CONS'),
    '6969.HK': ('思摩爾國際',   '新型煙草', 'CONS'),
    '1929.HK': ('周大福',       '珠寶零售', 'CONS'),
    '1913.HK': ('普拉達',       '奢侈品牌', 'CONS'),
    '1910.HK': ('新秀麗',       '旅遊消費', 'CONS'),
    '1179.HK': ('華住集團-S',   '酒店連鎖', 'CONS'),
    '9985.HK': ('衛龍美味',     '休閒零食', 'CONS'),
    '1318.HK': ('毛戈平',       '國貨美妝', 'CONS'),
    '2097.HK': ('蜜雪集團',     '現製茶飲', 'CONS'),
    '0325.HK': ('布魯可',       '拼搭潮玩', 'CONS'),
    '1876.HK': ('百威亞太',     '高端啤酒', 'CONS'),
    '0288.HK': ('萬洲國際',     '肉製品',   'CONS'),

    # --- 7. 黃金、銅鋁有色與煤炭資源 (RES) ---
    '2899.HK': ('紫金礦業',     '金銅龍頭', 'RES'),
    '1818.HK': ('招金礦業',     '黃金礦業', 'RES'),
    '1787.HK': ('山東黃金',     '黃金礦業', 'RES'),
    '2099.HK': ('中國黃金國際', '黃金礦業', 'RES'),
    '1378.HK': ('中國宏橋',     '高息鋁業', 'RES'),
    '2600.HK': ('中國鋁業',     '鋁業龍頭', 'RES'),
    '3993.HK': ('洛陽鉬業',     '銅鈷礦業', 'RES'),
    '0358.HK': ('江西銅業股份', '銅業龍頭', 'RES'),
    '1208.HK': ('五礦資源',     '海外銅礦', 'RES'),
    '1772.HK': ('贛鋒鋰業',     '鋰資源',   'RES'),
    '9696.HK': ('天齊鋰業',     '鋰資源',   'RES'),
    '1088.HK': ('中國神華',     '高息煤炭', 'RES'),
    '1171.HK': ('兗礦能源',     '煤炭資源', 'RES'),
    '1898.HK': ('中煤能源',     '高息煤炭', 'RES'),
    '0914.HK': ('海螺水泥',     '建材水泥', 'RES'),
    '3323.HK': ('中國建材',     '建材水泥', 'RES'),
    '2689.HK': ('玖龍紙業',     '造紙包裝', 'RES'),

    # --- 8. 油氣、電訊與電力公用高息 (ENERGY) ---
    '0883.HK': ('中國海洋石油', '高息油氣', 'ENERGY'),
    '0857.HK': ('中國石油股份', '高息油氣', 'ENERGY'),
    '0386.HK': ('中國石油化工', '高息油氣', 'ENERGY'),
    '0941.HK': ('中國移動',     '電訊高息', 'ENERGY'),
    '0728.HK': ('中國電信',     '電訊高息', 'ENERGY'),
    '0762.HK': ('中國聯通',     '電訊高息', 'ENERGY'),
    '0002.HK': ('中電控股',     '本地公用', 'ENERGY'),
    '0003.HK': ('香港中華煤氣', '本地公用', 'ENERGY'),
    '0006.HK': ('電能實業',     '本地公用', 'ENERGY'),
    '1038.HK': ('長江基建集團', '環球基建', 'ENERGY'),
    '0836.HK': ('華潤電力',     '火電綠電', 'ENERGY'),
    '0902.HK': ('華能國際電力', '火電公用', 'ENERGY'),
    '0916.HK': ('龍源電力',     '風電綠電', 'ENERGY'),
    '1816.HK': ('中廣核電力',   '核電高息', 'ENERGY'),
    '2688.HK': ('新奧能源',     '城市燃氣', 'ENERGY'),
    '1193.HK': ('華潤燃氣',     '城市燃氣', 'ENERGY'),
    '0968.HK': ('信義光能',     '光伏玻璃', 'ENERGY'),
    '3800.HK': ('協鑫科技',     '光伏硅料', 'ENERGY'),

    # --- 9. 工業製造、航運港口與物流航空 (IND) ---
    '1919.HK': ('中遠海控',     '高息航運', 'IND'),
    '0316.HK': ('東方海外國際', '集運航運', 'IND'),
    '1308.HK': ('海豐國際',     '亞洲航運', 'IND'),
    '2343.HK': ('太平洋航運',   '乾散航運', 'IND'),
    '0144.HK': ('招商局港口',   '高息港口', 'IND'),
    '0669.HK': ('創科實業',     '電動工具', 'IND'),
    '2338.HK': ('濰柴動力',     '重卡引擎', 'IND'),
    '3898.HK': ('時代電氣',     '軌交功率', 'IND'),
    '1766.HK': ('中國中車',     '軌交設備', 'IND'),
    '1157.HK': ('中聯重科',     '工程機械', 'IND'),
    '1882.HK': ('海天國際',     '注塑機械', 'IND'),
    '0390.HK': ('中國中鐵',     '中特估基建','IND'),
    '1186.HK': ('中國鐵建',     '中特估基建','IND'),
    '1800.HK': ('中國交通建設', '中特估基建','IND'),
    '2618.HK': ('京東物流',     '綜合物流', 'IND'),
    '0293.HK': ('國泰航空',     '本地航空', 'IND'),
    '0753.HK': ('中國國航',     '內地航空', 'IND'),
    '1055.HK': ('中國南方航空', '內地航空', 'IND'),
    '0267.HK': ('中信股份',     '綜合央企', 'IND'),

    # --- 10. 地產、物管與本地綜合企業 (PROP) ---
    '0001.HK': ('長和',         '綜合企業', 'PROP'),
    '1113.HK': ('長實集團',     '本地地產', 'PROP'),
    '0016.HK': ('新鴻基地產',   '本地地產', 'PROP'),
    '0012.HK': ('恒基地產',     '本地地產', 'PROP'),
    '0083.HK': ('信和置業',     '本地地產', 'PROP'),
    '0019.HK': ('太古股份公司A','本地綜合', 'PROP'),
    '0823.HK': ('領展房產基金', '本地REIT', 'PROP'),
    '1997.HK': ('九龍倉置業',   '本地收租', 'PROP'),
    '0066.HK': ('港鐵公司',     '本地公用', 'PROP'),
    '1109.HK': ('華潤置地',     '央企內房', 'PROP'),
    '0688.HK': ('中國海外發展', '央企內房', 'PROP'),
    '0960.HK': ('龍湖集團',     '民企內房', 'PROP'),
    '3900.HK': ('綠城中國',     '品質內房', 'PROP'),
    '0123.HK': ('越秀地產',     '國企內房', 'PROP'),
    '1209.HK': ('華潤萬象生活', '商管物管', 'PROP'),
    '2423.HK': ('貝殼-W',       '房產平台', 'PROP'),

    # --- 11. 澳門博彩與娛樂 (GAME) ---
    '0027.HK': ('銀河娛樂',     '澳門博彩', 'GAME'),
    '1928.HK': ('金沙中國',     '澳門博彩', 'GAME'),
    '2282.HK': ('美高梅中國',   '澳門博彩', 'GAME'),
    '1128.HK': ('永利澳門',     '澳門博彩', 'GAME'),
    '0880.HK': ('澳博控股',     '澳門博彩', 'GAME'),
    '0200.HK': ('新濠國際發展', '澳門博彩', 'GAME'),
}


def normalize_hk_ticker(raw_sym):
    """將 'SEHK: 5'、'00700'、'700.HK' 等格式統一轉為 Yahoo Finance 港股 4 位補零格式（如 '0005.HK'、'0700.HK'）"""
    if raw_sym is None or pd.isna(raw_sym):
        return None
    digits = re.sub(r'\D', '', str(raw_sym))
    if not digits:
        return None
    num = int(digits)
    if num <= 0 or num > 99999:
        return None
    return f"{num:04d}.HK"


def map_hk_sector_text(raw_text):
    """將 Wikipedia 嘅 HSI Sub-index 或 HSCEI Industry 對應至 11 大港股板塊代碼"""
    s = str(raw_text).strip().lower()
    if not s or s == 'nan':
        return None
    if any(k in s for k in ('information technology', 'software', 'internet', 'technology')):
        return 'TECH'
    if any(k in s for k in ('semiconductor', 'hardware', 'electronic')):
        return 'SEMI'
    if any(k in s for k in ('auto', 'vehicle', 'car')):
        return 'AUTO'
    if any(k in s for k in ('financ', 'bank', 'insur')):
        return 'FIN'
    if any(k in s for k in ('health', 'pharma', 'bio')):
        return 'PHARMA'
    if any(k in s for k in ('consumer', 'retail', 'food', 'beverage', 'apparel')):
        return 'CONS'
    if any(k in s for k in ('material', 'mining', 'metal', 'gold', 'coal')):
        return 'RES'
    if any(k in s for k in ('energy', 'utilit', 'telecom', 'oil', 'gas', 'power')):
        return 'ENERGY'
    if any(k in s for k in ('industrial', 'shipping', 'transport', 'conglomerate', 'commerce')):
        return 'IND'
    if any(k in s for k in ('propert', 'real estate')):
        return 'PROP'
    if any(k in s for k in ('gaming', 'casino', 'leisure')):
        return 'GAME'
    return None


# ==========================================
# 3. 動態獲取港股股票池 (Wikipedia HSI + HSCEI + 內建 11 大港股核心主題池)
# ==========================================
def fetch_hk_stock_universe():
    """從 Wikipedia 抓取恒生指數與恒生國企成分股，並無縫合併內建 11 大港股核心主題池"""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; HKStockRSBot/1.0)"}
    tickers_set = set()
    ticker_sector_map = {}
    ticker_name_map = {}

    sources = [
        ("https://en.wikipedia.org/wiki/Hang_Seng_Index", "Ticker", 40),
        ("https://en.wikipedia.org/wiki/Hang_Seng_China_Enterprises_Index", "Ticker", 30),
    ]

    for url, col_hint, min_rows in sources:
        try:
            resp = requests.get(url, headers=headers, timeout=20)
            resp.raise_for_status()
            tables = pd.read_html(io.StringIO(resp.text))
            for tbl in tables:
                cols = [str(c) for c in tbl.columns]
                sym_col = next((c for c in cols if col_hint.lower() in c.lower() or "symbol" in c.lower()), None)
                if not sym_col or len(tbl) < min_rows:
                    continue

                name_col = next((c for c in cols if "name" in c.lower() or "company" in c.lower()), None)
                sec_col = next(
                    (c for c in cols if any(k in c.lower() for k in ("industry", "sector", "sub-index"))),
                    None
                )

                for _, r in tbl.iterrows():
                    clean = normalize_hk_ticker(r.get(sym_col))
                    if not clean:
                        continue
                    tickers_set.add(clean)
                    if name_col and clean not in ticker_name_map and pd.notna(r.get(name_col)):
                        ticker_name_map[clean] = str(r.get(name_col)).strip()
                    if sec_col and clean not in ticker_sector_map:
                        sec_code = map_hk_sector_text(r.get(sec_col))
                        if sec_code:
                            ticker_sector_map[clean] = sec_code
                break
        except Exception as e:
            print(f"⚠️ 抓取成分股來源失敗 ({url}): {e}")

    # 內建核心主題股池優先提供中文簡稱與精準板塊分類
    for sym, (zh_name, _, sec_code) in CUSTOM_HK_STOCKS.items():
        tickers_set.add(sym)
        ticker_name_map[sym] = zh_name
        if sec_code in HK_SECTORS:
            ticker_sector_map[sym] = sec_code

    universe = sorted(tickers_set)
    print(
        f"✅ 成功載入港股核心監控池（HSI+HSCEI+HSTECH+11主題）：共 {len(universe)} 檔"
        f"（含 {len(CUSTOM_HK_STOCKS)} 檔精選主題股｜已匹配板塊 {len(ticker_sector_map)} 檔）"
    )
    return universe, ticker_sector_map, ticker_name_map


# ==========================================
# 4. 歷史上榜紀錄處理（按港股交易日去重，追蹤同榜升降與跨榜晉級）
# ==========================================
def load_previous_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"讀取歷史紀錄失敗：{e}")
    return {}


def save_current_history(buy_df, watch_df, early_df, trade_date, retention_cutoff_date=None):
    """保留近 30 個交易日內曾上榜的所有個股（不清空暫時落榜股），並記錄當日價位與止損位"""
    prev = load_previous_history()
    updated = {}

    if retention_cutoff_date is None:
        retention_cutoff_date = (
            datetime.now(ZoneInfo("Asia/Hong_Kong")).date() - timedelta(days=45)
        ).strftime('%Y-%m-%d')

    for t, payload in prev.items():
        recs = [
            r for r in payload.get('records', [])
            if isinstance(r, dict) and r.get('date', '') >= retention_cutoff_date
        ]
        if recs:
            updated[t] = {"records": recs[-HISTORY_RETENTION_TRADING_DAYS:]}

    combined = pd.concat([buy_df, watch_df, early_df], ignore_index=True)
    for _, row in combined.iterrows():
        t = row['ticker']
        if pd.notna(row.get('buy_rank')):
            rank = int(row['buy_rank'])
        elif pd.notna(row.get('watch_rank')):
            rank = int(row['watch_rank'])
        else:
            rank = int(row['early_rank'])
        bucket = row['bucket']

        records = list(updated.get(t, {}).get('records', []))
        entry = {
            "date": trade_date,
            "rank": rank,
            "bucket": bucket,
            "rs": int(row['rs_rating']),
            "price": round(float(row['price']), 2),
            "stop_price": round(float(row['stop_price']), 2),
        }

        records = [r for r in records if r.get('date') != trade_date]
        records.append(entry)
        records.sort(key=lambda r: r.get('date', ''))
        updated[t] = {"records": records[-HISTORY_RETENTION_TRADING_DAYS:]}

    with open(HISTORY_FILE, 'w', encoding='utf-8') as f:
        json.dump(updated, f, ensure_ascii=False, indent=2)


def calc_recent_buy_performance(prev_history, close_df, low_df, hsi_dates, trade_date):
    """用最新行情自動追蹤近 20 個交易日上榜主買股嘅 5D／10D 勝率、平均報酬與觸損率"""
    if not prev_history or close_df.empty or len(hsi_dates) < 6:
        return "📈 **近20日主買追蹤**：樣本累積中（待滿 5 個交易日後自動統計）"

    date_strs = [d.strftime('%Y-%m-%d') for d in hsi_dates]
    date_to_pos = {ds: idx for idx, ds in enumerate(date_strs)}
    window_start_idx = max(0, len(date_strs) - (PERF_TRACK_LOOKBACK_DAYS + 1))
    window_start_date = date_strs[window_start_idx]

    signals = []
    for t, payload in prev_history.items():
        if t not in close_df.columns:
            continue
        buy_recs = [
            r for r in payload.get('records', [])
            if r.get('bucket') == 'buy'
            and window_start_date <= r.get('date', '') < trade_date
            and r.get('date') in date_to_pos
        ]
        buy_recs.sort(key=lambda r: r['date'])

        last_sig_pos = None
        for r in buy_recs:
            pos = date_to_pos[r['date']]
            if last_sig_pos is not None and (pos - last_sig_pos) < 5:
                continue
            entry_price = r.get('price')
            if entry_price is None or not np.isfinite(float(entry_price)) or float(entry_price) <= 0:
                fallback_px = close_df[t].iloc[pos]
                if pd.isna(fallback_px) or not np.isfinite(fallback_px) or float(fallback_px) <= 0:
                    continue
                entry_price = float(fallback_px)
            else:
                entry_price = float(entry_price)

            raw_stop = r.get('stop_price')
            stop_price = (
                float(raw_stop)
                if raw_stop is not None and np.isfinite(float(raw_stop)) and float(raw_stop) > 0
                else None
            )
            signals.append((t, pos, entry_price, stop_price))
            last_sig_pos = pos

    n_bars = len(close_df)
    parts = []
    for horizon in (5, 10):
        rets = []
        stop_hits = 0
        stop_checked = 0
        for t, pos, entry_px, stop_px in signals:
            exit_pos = pos + horizon
            if exit_pos >= n_bars:
                continue
            exit_px = close_df[t].iloc[exit_pos]
            if pd.isna(exit_px) or not np.isfinite(exit_px):
                continue
            exit_px = float(exit_px)

            hit_stop = False
            if stop_px is not None and t in low_df.columns:
                stop_checked += 1
                fwd_lows = low_df[t].iloc[pos + 1:exit_pos + 1].dropna()
                if not fwd_lows.empty and float(fwd_lows.min()) <= stop_px:
                    hit_stop = True
                    stop_hits += 1

            realized_ret = ((stop_px - entry_px) / entry_px * 100.0) if hit_stop else ((exit_px - entry_px) / entry_px * 100.0)
            if np.isfinite(realized_ret):
                rets.append(realized_ret)

        if rets:
            win_rate = sum(1 for x in rets if x > 0) / len(rets) * 100.0
            avg_ret = float(np.mean(rets))
            if stop_checked > 0:
                stop_rate = stop_hits / stop_checked * 100.0
                stop_txt = f" · 觸損 {stop_rate:.0f}%"
            else:
                stop_txt = ""
            parts.append(f"{horizon}D 勝率 {win_rate:.0f}% · 均報 {avg_ret:+.1f}%{stop_txt} (n={len(rets)})")

    if not parts:
        return "📈 **近20日主買追蹤**：樣本累積中（待滿 5 個交易日後自動統計）"
    return f"📈 **近20日主買追蹤**：{'｜'.join(parts)}"


# ==========================================
# 5. 分批安全下載約 15 個月日線行情（防 SQLite 鎖死＋分段單線程補抓）
# ==========================================
def download_ohlcv_in_batches(
    ticker_list,
    batch_size=DOWNLOAD_BATCH_SIZE,
    sleep_sec=DOWNLOAD_BATCH_SLEEP,
    lookback_days=DOWNLOAD_LOOKBACK_DAYS
):
    """分批下載約 15 個月日線數據（足夠計算 252 日 12M 回報），限制並發並自動分段補抓失敗標的"""
    start_str = (date.today() - timedelta(days=lookback_days)).strftime('%Y-%m-%d')
    close_parts, high_parts, low_parts, vol_parts = [], [], [], []

    def _fetch_chunk(chunk, threads_opt):
        raw = yf.download(
            chunk,
            start=start_str,
            progress=False,
            auto_adjust=True,
            threads=threads_opt
        )
        if raw is None or raw.empty:
            return
        if isinstance(raw.columns, pd.MultiIndex):
            close_parts.append(raw['Close'])
            high_parts.append(raw['High'])
            low_parts.append(raw['Low'])
            vol_parts.append(raw['Volume'])
        else:
            sym = chunk[0]
            close_parts.append(raw[['Close']].rename(columns={'Close': sym}))
            high_parts.append(raw[['High']].rename(columns={'High': sym}))
            low_parts.append(raw[['Low']].rename(columns={'Low': sym}))
            vol_parts.append(raw[['Volume']].rename(columns={'Volume': sym}))

    def _merge(parts):
        cleaned = [p.dropna(axis=1, how='all') for p in parts if p is not None and not p.empty]
        if not cleaned:
            return pd.DataFrame()
        df = pd.concat(cleaned, axis=1)
        df.index = pd.to_datetime(df.index).tz_localize(None)
        return df.loc[:, ~df.columns.duplicated(keep='last')]

    print(f"📅 行情起始日期：{start_str}（約 15 個月，支援經典 3M–12M RS 計算）")
    for i in range(0, len(ticker_list), batch_size):
        chunk = ticker_list[i:i + batch_size]
        print(f"正在下載第 {i + 1}–{min(i + batch_size, len(ticker_list))} 檔港股行情...")
        try:
            _fetch_chunk(chunk, threads_opt=4)
        except Exception as e:
            print(f"⚠️ 批次 {i // batch_size + 1} 下載異常：{e}")

        if i + batch_size < len(ticker_list):
            time.sleep(sleep_sec)

    close_df = _merge(close_parts)
    high_df = _merge(high_parts)
    low_df = _merge(low_parts)
    vol_df = _merge(vol_parts)

    if close_df.empty:
        raise RuntimeError("❌ Yahoo Finance 全部批次下載失敗，無可用數據。")

    missing_syms = [
        t for t in ticker_list
        if t not in close_df.columns or close_df[t].dropna().empty
    ]
    if missing_syms and len(missing_syms) <= MAX_RETRY_MISSING:
        print(f"🔄 正在單線程分段補抓 {len(missing_syms)} 檔下載失敗標的：{', '.join(missing_syms)}")
        for j in range(0, len(missing_syms), 20):
            retry_chunk = missing_syms[j:j + 20]
            time.sleep(1.0)
            try:
                _fetch_chunk(retry_chunk, threads_opt=False)
            except Exception as e:
                print(f"⚠️ 補抓分段失敗（已略過）：{e}")
        close_df = _merge(close_parts)
        high_df = _merge(high_parts)
        low_df = _merge(low_parts)
        vol_df = _merge(vol_parts)

    return close_df, high_df, low_df, vol_df


def get_earnings_warning(ticker):
    """查詢下次業績日期（以香港日期計），回傳 (顯示文字, 是否亮紅燈, 剩餘天數)"""
    try:
        cal = yf.Ticker(ticker).calendar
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

        today = datetime.now(ZoneInfo("Asia/Hong_Kong")).date()
        valid_days = []
        for ed in earn_dates:
            if isinstance(ed, datetime):
                d = ed.date()
            elif isinstance(ed, date):
                d = ed
            elif isinstance(ed, pd.Timestamp):
                d = ed.date()
            else:
                continue
            diff = (d - today).days
            if diff >= 0:
                valid_days.append((diff, d))

        if valid_days:
            valid_days.sort(key=lambda x: x[0])
            days_left, next_d = valid_days[0]
            if days_left <= EARNINGS_WARN_DAYS:
                return f"🚨業績剩{days_left}日({next_d.strftime('%m/%d')})", True, days_left
            elif days_left <= 14:
                return f"📅業績 {next_d.strftime('%m/%d')}", False, days_left
            return "", False, days_left
    except Exception:
        pass
    return "", False, None


def build_synthetic_sector_indices(close_df, ticker_sector_map):
    """以各板塊成分股日報酬建立等權重合成指數（解決港股細分板塊 ETF 缺乏及流動性不足問題）"""
    daily_ret = close_df.pct_change(1, fill_method=None).clip(lower=-0.35, upper=0.35)
    sector_members = {sec: [] for sec in HK_SECTORS}
    for sym, sec in ticker_sector_map.items():
        if sec in sector_members and sym in daily_ret.columns:
            sector_members[sec].append(sym)

    sector_index_map = {}
    for sec, members in sector_members.items():
        if len(members) < 3:
            continue
        ew_ret = daily_ret[members].mean(axis=1, skipna=True).fillna(0.0)
        sec_idx = (1.0 + ew_ret).cumprod() * 100.0
        sector_index_map[sec] = sec_idx

    return pd.DataFrame(sector_index_map, index=close_df.index)


def calc_sector_rrg_states(close_df, sector_idx_df):
    """用 EMA 100 軸標準化 RRG 判定 11 大港股板塊等權合成指數嘅強弱象限"""
    hsi_s = close_df[BENCHMARK].dropna()
    sector_states = {}

    for sec_code, zh_name in HK_SECTORS.items():
        if sec_code not in sector_idx_df.columns:
            continue
        aligned = pd.concat([sector_idx_df[sec_code].rename('a'), hsi_s.rename('b')], axis=1, join='inner').dropna()
        aligned = aligned[(aligned['a'] > 0) & (aligned['b'] > 0)]
        if len(aligned) < 40:
            continue

        rel = aligned['a'] / aligned['b']
        raw_ratio = 100.0 * (rel.ewm(span=10, adjust=False).mean() / rel.ewm(span=40, adjust=False).mean())
        raw_mom = 100.0 * (raw_ratio.ewm(span=5, adjust=False).mean() / raw_ratio.ewm(span=15, adjust=False).mean())

        ratio_std = raw_ratio.rolling(60, min_periods=20).std().fillna(1.0).clip(lower=0.30)
        mom_std = raw_mom.rolling(60, min_periods=20).std().fillna(0.50).clip(lower=0.15)

        ratio_z = float(((raw_ratio - 100.0) / ratio_std).iloc[-1])
        mom_z = float(((raw_mom - 100.0) / mom_std).iloc[-1])
        if not (np.isfinite(ratio_z) and np.isfinite(mom_z)):
            continue

        if ratio_z >= 0 and mom_z >= 0:
            quad = 'Leading'
        elif ratio_z < 0 and mom_z >= 0:
            quad = 'Improving'
        elif ratio_z >= 0 and mom_z < 0:
            quad = 'Weakening'
        else:
            quad = 'Lagging'

        emoji, quad_zh = QUADRANT_META[quad]
        sector_states[sec_code] = {
            'code': sec_code,
            'name': zh_name,
            'quadrant': quad,
            'emoji': emoji,
            'quad_zh': quad_zh,
            'ratio_z': ratio_z,
            'bonus': SECTOR_QUAD_BONUS[quad],
        }

    return sector_states


def build_macro_header(close_df, trade_date, sector_states, intraday_meta):
    """頂部港股大市濾網（^HSI / 3033.HK 恒生科技 / 2828.HK 國企 / HSI 20D 波幅 + 四檔動態倉位係數 + 領先板塊）"""
    hsi_s = close_df[BENCHMARK].dropna()
    hsi_sma200 = float(hsi_s.rolling(200).mean().iloc[-1])
    hsi_sma50 = float(hsi_s.rolling(50).mean().iloc[-1])
    hsi_now = float(hsi_s.iloc[-1])
    hsi_prev = float(hsi_s.iloc[-2]) if len(hsi_s) >= 2 else hsi_now
    hsi_chg = ((hsi_now - hsi_prev) / hsi_prev * 100.0) if hsi_prev > 0 else 0.0

    hsi_above_200 = hsi_now >= hsi_sma200
    hsi_above_50 = hsi_now >= hsi_sma50
    if hsi_above_50 and hsi_above_200:
        hsi_emoji, hsi_state = "🟢", "強勢多頭 (企穩 50/200MA)"
    elif hsi_above_200:
        hsi_emoji, hsi_state = "🟡", "震盪整理 (破 50MA 守 200MA)"
    else:
        hsi_emoji, hsi_state = "🔴", "空頭警戒 (跌破 200MA，嚴控倉位)"

    tech_line = ""
    tech_weak = False
    if HSTECH_BENCHMARK in close_df.columns:
        tech_s = close_df[HSTECH_BENCHMARK].dropna()
        if len(tech_s) >= 50:
            tech_now = float(tech_s.iloc[-1])
            tech_sma50 = float(tech_s.rolling(50).mean().iloc[-1])
            tech_weak = tech_now < tech_sma50
            tech_e = "🟢" if not tech_weak else "🟠"
            tech_t = "企穩 50MA" if not tech_weak else "弱於 50MA"
            tech_line = f"\n{tech_e} **恒生科技 (3033.HK)** · {tech_t}"

    hscei_line = ""
    hscei_weak = False
    if HSCEI_BENCHMARK in close_df.columns:
        hscei_s = close_df[HSCEI_BENCHMARK].dropna()
        if len(hscei_s) >= 50:
            hscei_now = float(hscei_s.iloc[-1])
            hscei_sma50 = float(hscei_s.rolling(50).mean().iloc[-1])
            hscei_weak = hscei_now < hscei_sma50
            hscei_e = "🟢" if not hscei_weak else "🟠"
            hscei_t = "企穩 50MA" if not hscei_weak else "弱於 50MA"
            hscei_line = f"｜{hscei_e} **國企 (2828.HK)** · {hscei_t}"

    # 以恒指 20 日／60 日年化實際波動率取代已下架的 ^VHSI
    vol_line = ""
    rv_elevated = False
    rv_spike = False
    hsi_ret = hsi_s.pct_change(1).dropna()
    if len(hsi_ret) >= 60:
        rv20 = float(hsi_ret.tail(20).std() * np.sqrt(252) * 100.0)
        rv60 = float(hsi_ret.tail(60).std() * np.sqrt(252) * 100.0)
        rv_ratio = (rv20 / rv60) if rv60 > 0 else 1.0
        v_emoji = "🟢" if rv20 < 18 else ("🟡" if rv20 < 25 else ("🟠" if rv20 < 35 else "🔴"))
        rv_elevated = rv20 >= 25.0
        rv_spike = (rv_ratio >= 1.35 and rv20 >= 22.0) or (rv20 >= 35.0)
        r_tag = "短波飆升⚠️" if rv_spike else "正常"
        vol_line = f"\n{v_emoji} **恒指 20D 波幅** `{rv20:.1f}%` · 20/60D比 `{rv_ratio:.2f}` ({r_tag})"

    # 四檔動態倉位係數（最嚴格條件優先）
    if not hsi_above_200:
        macro_mult = 0.25
        macro_tier_emoji, macro_tier_label = "🔴", "空頭警戒"
        macro_reason = "恒指跌破 200MA"
    elif (not hsi_above_50) or rv_spike:
        macro_mult = 0.50
        macro_tier_emoji, macro_tier_label = "🟠", "中度警戒"
        reasons = []
        if not hsi_above_50:
            reasons.append("恒指破 50MA")
        if rv_spike:
            reasons.append("短波飆升")
        macro_reason = " + ".join(reasons)
    elif tech_weak or hscei_weak or rv_elevated:
        macro_mult = 0.75
        macro_tier_emoji, macro_tier_label = "🟡", "輕度警戒"
        reasons = []
        if tech_weak:
            reasons.append("科指弱於 50MA")
        if hscei_weak:
            reasons.append("國企弱於 50MA")
        if rv_elevated:
            reasons.append("波幅 ≥ 25%")
        macro_reason = " + ".join(reasons)
    else:
        macro_mult = 1.00
        macro_tier_emoji, macro_tier_label = "🟢", "全多頭"
        macro_reason = "大市健康"

    macro_risk = {
        'mult': macro_mult,
        'emoji': macro_tier_emoji,
        'label': macro_tier_label,
        'reason': macro_reason,
    }
    sizing_line = f"\n{macro_tier_emoji} **倉位係數** `{macro_mult:g}x` · {macro_tier_label} ({macro_reason})"

    leading_secs = sorted(
        [v for v in sector_states.values() if v['quadrant'] == 'Leading'],
        key=lambda x: x['ratio_z'],
        reverse=True
    )
    if leading_secs:
        lead_tags = " · ".join(f"`{s['name']}`" for s in leading_secs[:5])
        sector_line = f"\n🔥 **領先板塊**：{lead_tags}"
    else:
        sector_line = "\n🔥 **領先板塊**：暫無（資金高度防守）"

    if intraday_meta.get('is_intraday_bar'):
        title_line = f"### ⚡ 港股盤中環境濾網｜{trade_date}（香港 {intraday_meta['hkt_time']}）"
        intraday_note = (
            f"\n-# 📊 已扣除午休並按 {intraday_meta['vol_progress_pct']}% 進度換算全日預估量"
            f"（盤中僅供參考，唔會覆寫正式收市歷史排名）"
        )
    else:
        title_line = f"### 📡 港股環境濾網｜{trade_date}"
        intraday_note = ""

    header = (
        f"{title_line}\n"
        f"{hsi_emoji} **恒生指數 (^HSI)** `{hsi_now:,.0f}` (`{hsi_chg:+.1f}%`) · {hsi_state}"
        f"{tech_line}{hscei_line}"
        f"{vol_line}"
        f"{sizing_line}"
        f"{sector_line}"
        f"{intraday_note}"
    )
    return header, macro_risk


# ==========================================
# 6. 經典 IBD 3M–12M RS（63 日下行波動率）、防橫盤、止跌派發、業績避雷與三榜分流
# ==========================================
def run_stock_screener(prev_history=None):
    universe, ticker_sector_map, ticker_name_map = fetch_hk_stock_universe()
    macro_tickers = [BENCHMARK, HSTECH_BENCHMARK, HSCEI_BENCHMARK]
    all_symbols = sorted(set(universe + macro_tickers))

    close_raw, high_raw, low_raw, vol_raw = download_ohlcv_in_batches(
        all_symbols,
        batch_size=DOWNLOAD_BATCH_SIZE,
        sleep_sec=DOWNLOAD_BATCH_SLEEP,
        lookback_days=DOWNLOAD_LOOKBACK_DAYS
    )

    if BENCHMARK not in close_raw.columns or close_raw[BENCHMARK].dropna().empty:
        raise ValueError(f"❌ 無法取得基準 {BENCHMARK} 數據。")

    hsi_dates = close_raw[BENCHMARK].dropna().index
    close_df = close_raw.reindex(hsi_dates).ffill(limit=2)
    high_df = high_raw.reindex(hsi_dates).ffill(limit=2)
    low_df = low_raw.reindex(hsi_dates).ffill(limit=2)
    vol_df = vol_raw.reindex(hsi_dates).fillna(0.0).astype(float)

    if len(close_df) < 253:
        raise ValueError(f"❌ 恒指數據不足 253 個交易日（目前僅 {len(close_df)} 筆），無法計算完整 12M RS。")

    # 港股盤中自動偵測與全日預估量換算（早市 09:30–12:00 150分 ＋ 午休 12:00–13:00 ＋ 午市 13:00–16:00 180分 ＝ 330分）
    hkt_now = datetime.now(ZoneInfo("Asia/Hong_Kong"))
    hkt_min = hkt_now.hour * 60 + hkt_now.minute
    is_intraday_bar = (
        hkt_now.weekday() < 5
        and (9 * 60 + 30) <= hkt_min < (16 * 60)
        and hsi_dates[-1].date() == hkt_now.date()
    )
    vol_progress_pct = None
    if is_intraday_bar:
        if hkt_min < 12 * 60:
            elapsed_min = max(hkt_min - (9 * 60 + 30), 0)
        elif hkt_min < 13 * 60:
            elapsed_min = 150
        else:
            elapsed_min = 150 + min(hkt_min - (13 * 60), 180)
        elapsed_frac = max(elapsed_min / 330.0, 0.08)
        vol_progress = min(elapsed_frac ** 0.78, 1.0)
        vol_df.iloc[-1] = vol_df.iloc[-1] / vol_progress
        vol_progress_pct = int(round(vol_progress * 100))
        print(f"⚡ 盤中模式（香港 {hkt_now.strftime('%H:%M %Z')}）：已扣除午休並按 {vol_progress_pct}% 進度換算全日預估量")

    intraday_meta = {
        'is_intraday_bar': is_intraday_bar,
        'hkt_time': hkt_now.strftime('%H:%M %Z'),
        'vol_progress_pct': vol_progress_pct,
    }

    trade_date = hsi_dates[-1].strftime('%Y-%m-%d')
    retention_idx = max(0, len(hsi_dates) - HISTORY_RETENTION_TRADING_DAYS)
    retention_cutoff_date = hsi_dates[retention_idx].strftime('%Y-%m-%d')

    sector_idx_df = build_synthetic_sector_indices(close_df, ticker_sector_map)
    sector_states = calc_sector_rrg_states(close_df, sector_idx_df)
    macro_header, macro_risk = build_macro_header(
        close_df, trade_date, sector_states, intraday_meta
    )
    macro_mult = float(macro_risk['mult'])

    perf_summary = calc_recent_buy_performance(
        prev_history or {}, close_df, low_df, hsi_dates, trade_date
    )

    # 計算多週期回報與 63 日（1 季）下行波動率（Downside Deviation，下限 1.2%，只罰下跌日）
    daily_ret = close_df.pct_change(1, fill_method=None)
    neg_daily_ret = daily_ret.clip(upper=0.0)
    downside_vol_63d = (
        np.sqrt((neg_daily_ret ** 2).rolling(RS_VOL_WINDOW, min_periods=30).mean().iloc[-1]) * 100.0
    ).clip(lower=RS_VOL_FLOOR_PCT)

    r_1m = close_df.pct_change(21, fill_method=None).iloc[-1]
    r_3m = close_df.pct_change(63, fill_method=None).iloc[-1]
    r_6m = close_df.pct_change(126, fill_method=None).iloc[-1]
    r_9m = close_df.pct_change(189, fill_method=None).iloc[-1]
    r_12m = close_df.pct_change(252, fill_method=None).iloc[-1]

    sec_r_1m = sector_idx_df.pct_change(21, fill_method=None).iloc[-1] if not sector_idx_df.empty else pd.Series(dtype=float)
    sec_r_3m = sector_idx_df.pct_change(63, fill_method=None).iloc[-1] if not sector_idx_df.empty else pd.Series(dtype=float)

    hsi_1m = float(r_1m[BENCHMARK]) if pd.notna(r_1m[BENCHMARK]) else 0.0
    hsi_3m = float(r_3m[BENCHMARK]) if pd.notna(r_3m[BENCHMARK]) else 0.0
    hsi_6m = float(r_6m[BENCHMARK]) if pd.notna(r_6m[BENCHMARK]) else hsi_3m
    hsi_9m = float(r_9m[BENCHMARK]) if pd.notna(r_9m[BENCHMARK]) else hsi_6m
    hsi_12m = float(r_12m[BENCHMARK]) if pd.notna(r_12m[BENCHMARK]) else hsi_9m

    # Step A：對全體有效股票計算經典 IBD 3M–12M 權重 ÷ 63 日下行波動率（下限 1.2%），映射為 1–99 評分
    raw_rs_map = {}
    for t in universe:
        if t not in close_df.columns or pd.isna(close_df[t].iloc[-1]):
            continue
        if pd.isna(r_3m.get(t)):
            continue
        vol_val = downside_vol_63d.get(t)
        if pd.isna(vol_val) or not np.isfinite(vol_val) or float(vol_val) <= 0:
            continue

        e3m = float((r_3m[t] - hsi_3m) * 100.0)
        e6m = float((r_6m[t] - hsi_6m) * 100.0) if pd.notna(r_6m.get(t)) else e3m
        e9m = float((r_9m[t] - hsi_9m) * 100.0) if pd.notna(r_9m.get(t)) else e6m
        e12m = float((r_12m[t] - hsi_12m) * 100.0) if pd.notna(r_12m.get(t)) else e9m

        weighted_excess = (
            (e3m * RS_WEIGHT_3M)
            + (e6m * RS_WEIGHT_6M)
            + (e9m * RS_WEIGHT_9M)
            + (e12m * RS_WEIGHT_12M)
        )
        score = weighted_excess / float(vol_val)
        if np.isfinite(score):
            raw_rs_map[t] = score

    rs_series = pd.Series(raw_rs_map, dtype=float).replace([np.inf, -np.inf], np.nan).dropna()
    if rs_series.empty:
        raise ValueError("❌ 錯誤：無法計算任何有效個股嘅 RS 分數，請檢查行情數據源。")

    n_valid = len(rs_series)
    asc_rank = rs_series.rank(method='average', ascending=True)
    rs_rating_map = (
        (1 + (asc_rank - 1) / max(n_valid - 1, 1) * 98)
        .round()
        .clip(1, 99)
        .astype(int)
        .to_dict()
    )

    # Step B：逐檔執行趨勢模板、橫盤過濾、全買區止跌＋近3日派發日濾網、真縮量 VCP、真龍頭與 RS 45–79 潛伏分流
    passed_candidates = []
    ma_filtered_cnt = 0

    for t, raw_rs in rs_series.items():
        rs_rating = rs_rating_map.get(t, 1)
        if rs_rating < EARLY_RS_MIN:
            continue

        c = close_df[t].dropna()
        if len(c) < 65:
            continue
        h = high_df[t].reindex(c.index).ffill()
        l = low_df[t].reindex(c.index).ffill()
        v = vol_df[t].reindex(c.index).fillna(0.0)

        price = float(c.iloc[-1])
        if not np.isfinite(price) or price < MIN_PRICE:
            continue

        avg_vol_20 = float(v.tail(20).mean())
        avg_dollar_vol = price * avg_vol_20
        if avg_dollar_vol < MIN_AVG_DOLLAR_VOL:
            continue

        ema21_series = c.ewm(span=21, adjust=False).mean()
        ema21 = float(ema21_series.iloc[-1])
        ema21_prev = (
            float(ema21_series.iloc[-(EARLY_EMA21_SLOPE_DAYS + 1)])
            if len(ema21_series) > EARLY_EMA21_SLOPE_DAYS
            else ema21
        )
        if pd.isna(ema21) or not np.isfinite(ema21) or pd.isna(ema21_prev) or not np.isfinite(ema21_prev):
            continue
        ema21_rising_or_flat = ema21 >= ema21_prev

        sma50 = float(c.rolling(50).mean().iloc[-1]) if len(c) >= 50 else np.nan
        sma150 = float(c.rolling(150).mean().iloc[-1]) if len(c) >= 150 else np.nan
        if len(c) >= 200:
            sma200_series = c.rolling(200).mean()
            sma200 = float(sma200_series.iloc[-1])
            sma200_prev20 = float(sma200_series.iloc[-21]) if len(sma200_series) >= 220 else sma200
        else:
            sma200, sma200_prev20 = np.nan, np.nan

        high_52w = float(h.tail(252).max())
        low_52w = float(l.tail(252).min())
        if pd.isna(high_52w) or pd.isna(low_52w) or high_52w <= 0 or low_52w <= 0:
            continue

        dist_high_pct = (high_52w - price) / high_52w * 100.0
        above_low_pct = (price - low_52w) / low_52w * 100.0

        # 14 日 Wilder ATR 與四檔大市係數聯動 1% 單筆風險倉位
        prev_c = c.shift(1)
        tr = pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)
        atr_val = tr.ewm(alpha=1 / ATR_PERIOD, min_periods=ATR_PERIOD, adjust=False).mean().iloc[-1]
        if pd.isna(atr_val) or not np.isfinite(atr_val):
            continue

        atr_14 = float(atr_val)
        atr_pct = (atr_14 / price * 100.0) if price > 0 else 0.0

        # 橫盤過濾（M&A / 私有化死水過濾）：盤中自動用已完成日 K，避免半截 K 線誤殺
        bar_range_pct = ((h - l) / c).replace([np.inf, -np.inf], np.nan)
        completed_ranges = bar_range_pct.iloc[:-1] if (is_intraday_bar and len(bar_range_pct) > 25) else bar_range_pct
        avg_range_10d_pct = float(completed_ranges.tail(10).mean() * 100.0) if not completed_ranges.tail(10).dropna().empty else 0.0
        if (
            not np.isfinite(avg_range_10d_pct)
            or avg_range_10d_pct < MA_FILTER_MIN_RANGE_10D_PCT
            or atr_pct < MA_FILTER_MIN_ATR_PCT
        ):
            ma_filtered_cnt += 1
            continue

        stop_price = max(price - ATR_MULTIPLIER * atr_14, 0.0)
        stop_pct = ((price - stop_price) / price * 100.0) if price > 0 else 8.0

        base_pos = min((RISK_PER_TRADE_PCT / max(stop_pct, 1.5)) * 100.0, MAX_SINGLE_POS_PCT)
        pos_size = base_pos * macro_mult

        ext_ema21_pct = ((price - ema21) / ema21 * 100.0) if ema21 > 0 else 0.0
        rel_vol = float(v.iloc[-1] / avg_vol_20) if avg_vol_20 > 0 else 1.0

        # VCP 縮量比與波幅收斂比：盤中統一使用已完成日 K
        completed_vol = v.iloc[:-1] if (is_intraday_bar and len(v) > 25) else v
        vcp_vol_5 = float(completed_vol.tail(5).mean())
        vcp_vol_20 = float(completed_vol.tail(20).mean())
        vol_dry_ratio = float(vcp_vol_5 / vcp_vol_20) if vcp_vol_20 > 0 else 1.0

        range_5d = completed_ranges.tail(5).mean()
        range_20d = completed_ranges.tail(20).mean()
        vcp_ratio = float(range_5d / range_20d) if pd.notna(range_5d) and pd.notna(range_20d) and range_20d > 0 else 1.0

        raw_chg = daily_ret[t].iloc[-1] if t in daily_ret.columns else np.nan
        chg_1d_pct = float(raw_chg * 100.0) if pd.notna(raw_chg) and np.isfinite(raw_chg) else 0.0

        # 當日收盤位置比率（衡量下影線支撐）、當日止跌濾網與近 3 日重度機構派發日偵測
        day_high = float(h.iloc[-1])
        day_low = float(l.iloc[-1])
        day_range = day_high - day_low
        close_pos = ((price - day_low) / day_range) if day_range > 0 else 0.5

        no_heavy_sell = (chg_1d_pct >= 0.0) or (rel_vol <= PULLBACK_MAX_DOWN_VOL)
        has_lower_wick_support = (day_range > 0) and (close_pos >= PULLBACK_MIN_CLOSE_POS)
        is_stabilized = no_heavy_sell or has_lower_wick_support

        ret_pct_series = c.pct_change(1, fill_method=None) * 100.0
        vol_20_series = v.rolling(20, min_periods=10).mean()
        dist_day_flags = (
            (ret_pct_series <= DIST_DAY_DROP_PCT)
            & (vol_20_series > 0)
            & ((v / vol_20_series) >= DIST_DAY_VOL_RATIO)
        )
        has_recent_dist_day = bool(dist_day_flags.tail(DIST_DAY_LOOKBACK).any())

        # 中文簡稱、主題標籤與 Top-Down 板塊聯動加減分
        stock_name = ticker_name_map.get(t, "")
        theme_tag = CUSTOM_HK_STOCKS[t][1] if t in CUSTOM_HK_STOCKS else ""
        sec_code = ticker_sector_map.get(t)
        sec_info = sector_states.get(sec_code) if sec_code else None
        if sec_info:
            sector_name = sec_info['name']
            sector_label = f"{sec_info['name']}({sec_info['emoji']}{sec_info['quad_zh']})"
            sector_bonus = float(sec_info['bonus'])
        else:
            sector_name = "其他"
            sector_label = "其他行業"
            sector_bonus = 0.0

        # 真龍頭指標 1：RS Line 創 52 週新高偵測（個股收市價 ÷ 恒指收市價）
        rs_line_tag = ""
        rs_line_bonus = 0.0
        hsi_aligned = close_df[BENCHMARK].reindex(c.index).ffill()
        rs_line = (c / hsi_aligned).replace([np.inf, -np.inf], np.nan).dropna()
        if len(rs_line) >= 120:
            rs_window = rs_line.tail(252)
            rs_now = float(rs_window.iloc[-1])
            rs_52w_high = float(rs_window.max())
            if np.isfinite(rs_now) and np.isfinite(rs_52w_high) and rs_52w_high > 0:
                if rs_now >= rs_52w_high * RS_LINE_HIGH_TOLERANCE:
                    if dist_high_pct >= RS_BLUE_DOT_MIN_DIST:
                        rs_line_tag = "🔵RS先行創高"
                        rs_line_bonus = RS_BLUE_DOT_BONUS
                    else:
                        rs_line_tag = "⚡RS創年高"
                        rs_line_bonus = RS_NEW_HIGH_BONUS

        # 真龍頭指標 2：個股相對所屬板塊等權合成指數領跑驗證（1M & 3M 雙週期）
        sector_alpha_tag = ""
        sector_alpha_bonus = 0.0
        if (
            sec_code
            and sec_code in sec_r_1m.index
            and sec_code in sec_r_3m.index
            and pd.notna(r_1m.get(t))
            and pd.notna(r_3m.get(t))
            and pd.notna(sec_r_1m.get(sec_code))
            and pd.notna(sec_r_3m.get(sec_code))
        ):
            alpha_1m = float((r_1m[t] - sec_r_1m[sec_code]) * 100.0)
            alpha_3m = float((r_3m[t] - sec_r_3m[sec_code]) * 100.0)
            if np.isfinite(alpha_1m) and np.isfinite(alpha_3m):
                if alpha_1m > 0 and alpha_3m > 0:
                    sector_alpha_tag = f"👑跑贏板塊(3M {alpha_3m:+.0f}%)"
                    sector_alpha_bonus = SECTOR_LEADER_BONUS
                elif alpha_1m < 0 and alpha_3m < 0:
                    sector_alpha_tag = f"🐢落後板塊(3M {alpha_3m:+.0f}%)"
                    sector_alpha_bonus = SECTOR_LAGGARD_PENALTY

        is_vcp = (
            vcp_ratio <= VCP_RANGE_RATIO_MAX
            and vol_dry_ratio <= VCP_VOL_RATIO_MAX
            and dist_high_pct <= VCP_MAX_DIST_HIGH_PCT
        )
        in_ema21_band = (BUY_ZONE_MIN_EXT <= ext_ema21_pct <= EMA21_PULLBACK_MAX_EXT)
        is_ema21_pullback = in_ema21_band and is_stabilized and not has_recent_dist_day

        # 路徑 A：RS 80+ 強勢龍頭主榜（Embed 1/3 buy 與 Embed 2/3 watch，維持標準多頭排列）
        if rs_rating >= MIN_RS_RATING:
            if any(pd.isna(x) or not np.isfinite(x) for x in (sma50, sma150, sma200, sma200_prev20)):
                continue
            if not (price > sma50 > sma150 > sma200):
                continue
            if sma200 < sma200_prev20:
                continue
            if dist_high_pct > MAX_DIST_52W_HIGH_PCT or above_low_pct < MIN_ABOVE_52W_LOW_PCT:
                continue

            in_buy_zone = (BUY_ZONE_MIN_EXT <= ext_ema21_pct <= BUY_ZONE_MAX_EXT)
            is_breakout = (dist_high_pct <= 4.0 and rel_vol >= 1.25 and chg_1d_pct > 0)

            if in_buy_zone and is_stabilized and not has_recent_dist_day:
                bucket = 'buy'
                if is_vcp and is_ema21_pullback:
                    setup_tag = "💎VCP+EMA21共振"
                    setup_bonus = 10.0
                elif is_breakout:
                    setup_tag = "🚀放量突破"
                    setup_bonus = 8.0
                elif is_vcp:
                    setup_tag = "🎯VCP縮量緊湊"
                    setup_bonus = 7.0
                elif is_ema21_pullback:
                    if has_lower_wick_support and chg_1d_pct < 0:
                        setup_tag = "🛡️回踩EMA21(下影線)"
                    else:
                        setup_tag = "🛡️回踩EMA21"
                    setup_bonus = 6.0
                else:
                    setup_tag = "✅健康趨勢區"
                    setup_bonus = 3.0

                tightness_score = max(0.0, 10.0 - abs(ext_ema21_pct - 2.0) * 1.2)
                near_high_score = max(0.0, 10.0 - dist_high_pct * 0.5)
                composite_score = (
                    float(rs_rating)
                    + tightness_score
                    + near_high_score
                    + setup_bonus
                    + sector_bonus
                    + rs_line_bonus
                    + sector_alpha_bonus
                )
            else:
                bucket = 'watch'
                if in_buy_zone and has_recent_dist_day:
                    setup_tag = "⚠️近3日放量派發(勿接刀)"
                elif in_buy_zone and not is_stabilized:
                    setup_tag = "⚠️放量下跌(勿接刀)"
                elif ext_ema21_pct > BUY_ZONE_MAX_EXT:
                    setup_tag = "⚠️乖離偏高(等回踩)"
                else:
                    setup_tag = "⏳破EMA21觀察"
                capped_raw_rs = min(max(float(raw_rs), -10.0), 15.0)
                composite_score = (
                    float(rs_rating)
                    + (capped_raw_rs * 0.5)
                    + (sector_bonus * 0.5)
                    + rs_line_bonus
                    + (sector_alpha_bonus * 0.5)
                )

        # 路徑 B：RS 45–79 潛伏起漲／早期轉勢榜單（Embed 3/3 early：不限 50/200MA，企穩 EMA21 且轉平向上 + 1M 跑贏恒指 ≥ +3%）
        else:
            if dist_high_pct > EARLY_MAX_DIST_HIGH_PCT or above_low_pct < EARLY_MIN_ABOVE_LOW_PCT:
                continue
            if not ema21_rising_or_flat:
                continue

            excess_1m_pct = float((r_1m[t] - hsi_1m) * 100.0) if pd.notna(r_1m.get(t)) else -99.0
            if not np.isfinite(excess_1m_pct) or excess_1m_pct < EARLY_MIN_EXCESS_1M_PCT:
                continue

            in_early_zone = (BUY_ZONE_MIN_EXT <= ext_ema21_pct <= EARLY_BUY_MAX_EXT)
            if not (in_early_zone and is_stabilized and not has_recent_dist_day):
                continue

            bucket = 'early'
            below_sma50 = pd.notna(sma50) and np.isfinite(sma50) and (price < sma50)
            low_prefix = "低50MA·" if below_sma50 else ""

            if is_vcp and is_ema21_pullback:
                setup_tag = f"🌱起漲共振({low_prefix}1M+{excess_1m_pct:.0f}%)"
                setup_bonus = 9.0
            elif is_vcp:
                setup_tag = f"🌱縮量蓄勢({low_prefix}1M+{excess_1m_pct:.0f}%)"
                setup_bonus = 7.5
            elif is_ema21_pullback:
                tag_name = "低位轉勢" if below_sma50 else "回踩轉強"
                setup_tag = f"🌱{tag_name}({low_prefix}1M+{excess_1m_pct:.0f}%)"
                setup_bonus = 6.5
            else:
                tag_name = "低位轉勢" if below_sma50 else "動能抬頭"
                setup_tag = f"🌱{tag_name}({low_prefix}1M+{excess_1m_pct:.0f}%)"
                setup_bonus = 4.0

            momentum_lift = min(excess_1m_pct * 0.8, 12.0)
            composite_score = (
                (rs_rating * 0.55)
                + momentum_lift
                + setup_bonus
                + sector_bonus
                + rs_line_bonus
                + sector_alpha_bonus
            )

        passed_candidates.append({
            'ticker': t,
            'name': stock_name,
            'price': price,
            'chg_1d': chg_1d_pct,
            'rs_rating': rs_rating,
            'raw_rs': float(raw_rs),
            'ext_ema21': ext_ema21_pct,
            'dist_high': dist_high_pct,
            'rel_vol': rel_vol,
            'vol_dry_ratio': vol_dry_ratio,
            'vcp_ratio': vcp_ratio,
            'is_vcp_setup': bool(bucket in ('buy', 'early') and is_vcp),
            'stop_price': stop_price,
            'stop_pct': stop_pct,
            'pos_size': pos_size,
            'theme_tag': theme_tag,
            'sector_name': sector_name,
            'sector_label': sector_label,
            'sector_bonus': sector_bonus,
            'rs_line_tag': rs_line_tag,
            'sector_alpha_tag': sector_alpha_tag,
            'setup_tag': setup_tag,
            'bucket': bucket,
            'composite_score': composite_score,
        })

    if ma_filtered_cnt > 0:
        print(f"🧹 橫盤死水過濾：已剔除 {ma_filtered_cnt} 檔極低波幅／橫盤標的")

    # Step C：檢查候選名單業績日期（≤ 5 天內自動降級移入 watch 並補位，6–7 天保留並亮紅燈）
    df_all = pd.DataFrame(passed_candidates)
    earnings_cache = {}
    buy_demoted_cnt = 0
    early_demoted_cnt = 0

    def _lookup_earnings(sym):
        if sym not in earnings_cache:
            earnings_cache[sym] = get_earnings_warning(sym)
            time.sleep(0.15)
        return earnings_cache[sym]

    if df_all.empty:
        buy_df = pd.DataFrame()
        watch_df = pd.DataFrame()
        early_df = pd.DataFrame()
    else:
        buy_pool = (
            df_all[df_all['bucket'] == 'buy']
            .sort_values(by=['composite_score', 'rs_rating'], ascending=False)
            .head(TOP_BUY_COUNT + EARNINGS_CANDIDATE_BUFFER)
        )
        early_pool = (
            df_all[df_all['bucket'] == 'early']
            .sort_values(by=['composite_score', 'rs_rating'], ascending=False)
            .head(TOP_EARLY_COUNT + EARNINGS_CANDIDATE_BUFFER)
        )
        watch_pool = (
            df_all[df_all['bucket'] == 'watch']
            .sort_values(by=['composite_score', 'rs_rating'], ascending=False)
            .head(TOP_WATCH_COUNT)
        )

        print("正在檢查候選榜單個股嘅近期業績避雷日期（香港時區，≤5日自動轉觀察）...")
        demoted_watch_rows = []

        final_buy_rows = []
        for _, r in buy_pool.iterrows():
            if len(final_buy_rows) >= TOP_BUY_COUNT:
                break
            row_dict = r.to_dict()
            note, is_warn, days_left = _lookup_earnings(row_dict['ticker'])
            row_dict['earnings_note'] = note
            row_dict['earnings_warn'] = is_warn
            if days_left is not None and days_left <= EARNINGS_DEMOTE_DAYS:
                row_dict['bucket'] = 'watch'
                row_dict['is_vcp_setup'] = False
                row_dict['setup_tag'] = f"🚨業績避雷(剩{days_left}日)"
                demoted_watch_rows.append(row_dict)
                buy_demoted_cnt += 1
            else:
                final_buy_rows.append(row_dict)

        final_early_rows = []
        for _, r in early_pool.iterrows():
            if len(final_early_rows) >= TOP_EARLY_COUNT:
                break
            row_dict = r.to_dict()
            note, is_warn, days_left = _lookup_earnings(row_dict['ticker'])
            row_dict['earnings_note'] = note
            row_dict['earnings_warn'] = is_warn
            if days_left is not None and days_left <= EARNINGS_DEMOTE_DAYS:
                row_dict['bucket'] = 'watch'
                row_dict['is_vcp_setup'] = False
                row_dict['setup_tag'] = f"🚨業績避雷(剩{days_left}日)"
                demoted_watch_rows.append(row_dict)
                early_demoted_cnt += 1
            else:
                final_early_rows.append(row_dict)

        watch_rows_combined = list(demoted_watch_rows)
        seen_watch = {row['ticker'] for row in watch_rows_combined}
        for _, r in watch_pool.iterrows():
            row_dict = r.to_dict()
            if row_dict['ticker'] in seen_watch:
                continue
            note, is_warn, _ = _lookup_earnings(row_dict['ticker'])
            row_dict['earnings_note'] = note
            row_dict['earnings_warn'] = is_warn
            watch_rows_combined.append(row_dict)
            seen_watch.add(row_dict['ticker'])

        buy_df = pd.DataFrame(final_buy_rows)
        if not buy_df.empty:
            buy_df = buy_df.reset_index(drop=True)
            buy_df['buy_rank'] = buy_df.index + 1

        early_df = pd.DataFrame(final_early_rows)
        if not early_df.empty:
            early_df = early_df.reset_index(drop=True)
            early_df['early_rank'] = early_df.index + 1

        watch_df = pd.DataFrame(watch_rows_combined)
        if not watch_df.empty:
            watch_df = (
                watch_df
                .sort_values(by=['composite_score', 'rs_rating'], ascending=False)
                .head(TOP_WATCH_COUNT)
                .reset_index(drop=True)
            )
            watch_df['watch_rank'] = watch_df.index + 1

        earnings_demoted_cnt = buy_demoted_cnt + early_demoted_cnt
        if earnings_demoted_cnt > 0:
            print(f"🚨 業績避雷降級：已將 {earnings_demoted_cnt} 檔 ≤{EARNINGS_DEMOTE_DAYS} 日業績股移入觀察榜並自動補位")

    earnings_demoted_cnt = buy_demoted_cnt + early_demoted_cnt
    funnel_stats = {
        'universe_cnt': n_valid,
        'trend_cnt': len(df_all),
        'buy_cnt': max(0, int((df_all['bucket'] == 'buy').sum()) - buy_demoted_cnt) if not df_all.empty else 0,
        'watch_cnt': (int((df_all['bucket'] == 'watch').sum()) + earnings_demoted_cnt) if not df_all.empty else 0,
        'early_cnt': max(0, int((df_all['bucket'] == 'early').sum()) - early_demoted_cnt) if not df_all.empty else 0,
        'ma_filtered_cnt': ma_filtered_cnt,
        'earnings_demoted_cnt': earnings_demoted_cnt,
    }
    return (
        buy_df, watch_df, early_df, macro_header, macro_risk, trade_date,
        funnel_stats, intraday_meta, perf_summary, retention_cutoff_date
    )


# ==========================================
# 7. 手機精簡卡片排版、板塊分佈摘要、自動拆分防爆字與 Discord 推送
# ==========================================
def format_futu_link(ticker, stock_name=""):
    """將港股代號轉成富途牛牛直開行情超連結（5 位數補零，如 00700-HK）"""
    digits = re.sub(r'\D', '', str(ticker))
    futu_code = f"{int(digits):05d}" if digits else ticker
    display_label = f"{ticker} {stock_name}".strip() if stock_name else ticker
    return f"[**{display_label}**](https://www.futunn.com/hk/stock/{futu_code}-HK)"


def format_sector_distribution(df):
    """統計榜單內嘅板塊佔比，讓集中度一目了然（唔強制限制名額）"""
    if df.empty or 'sector_name' not in df.columns:
        return ""
    counts = df['sector_name'].fillna('其他').value_counts()
    parts = [f"{sec} {int(cnt)}" for sec, cnt in counts.items()]
    return f"-# 📊 板塊分佈：{'｜'.join(parts)}"


def resolve_history_badge(past_recs, current_bucket, current_rank):
    """精準區分同榜排名升降與跨榜晉級／轉移，避免潛伏升主買卻顯示 ▼ 誤導"""
    if not past_recs:
        return "🆕"

    last_rec = past_recs[-1]
    prev_bucket = last_rec.get('bucket')
    prev_r = last_rec.get('rank')

    if prev_bucket == current_bucket and prev_r is not None:
        diff = int(prev_r) - current_rank
        if diff > 0:
            return f"▲{diff}"
        if diff < 0:
            return f"▼{abs(diff)}"
        return "─"

    if current_bucket == 'buy':
        if prev_bucket == 'early':
            return "⬆️晉級"
        if prev_bucket == 'watch':
            return "🎯回買區"
    elif current_bucket == 'watch':
        if prev_bucket == 'buy':
            return "↗️轉觀察"
        if prev_bucket == 'early':
            return "⬆️轉觀察"
    elif current_bucket == 'early':
        if prev_bucket in ('buy', 'watch'):
            return "↘️降潛伏"

    return "🆕"


def build_stock_card_list(df, prev_history, trade_date, list_style='buy', is_intraday=False):
    if df.empty:
        return ["-# 暫無符合條件嘅個股，建議保留現金耐心等待。"]

    vol_label = "預估量" if is_intraday else "量比"
    cards = []
    for idx, row in df.iterrows():
        rank = idx + 1
        t = row['ticker']
        stock_name = row.get('name', '')

        past_recs = [r for r in prev_history.get(t, {}).get('records', []) if r.get('date') != trade_date]
        badge_hist = resolve_history_badge(past_recs, list_style, rank)

        if row.get('earnings_warn'):
            lead_emoji = "🚨"
        elif list_style == 'buy':
            lead_emoji = "🟢"
        elif list_style == 'early':
            lead_emoji = "🌱"
        else:
            lead_emoji = "🟡"

        earn_str = f" · {row['earnings_note']}" if row.get('earnings_note') else ""

        bonus_val = float(row.get('sector_bonus', 0.0))
        bonus_txt = f" {bonus_val:+.0f}分" if bonus_val != 0 else ""
        sec_str = f"{row.get('sector_label', '其他行業')}{bonus_txt}"
        theme_tag = row.get('theme_tag', '')
        tag_prefix = f"🏷️{theme_tag}｜" if theme_tag else "板塊："

        line_1 = (
            f"{lead_emoji} **#{rank:02d}** {format_futu_link(t, stock_name)} "
            f"`HK${row['price']:.2f}` ({row['chg_1d']:+.1f}%) `RS {int(row['rs_rating']):02d}` {badge_hist}"
        )
        line_2 = f"-#  {tag_prefix}{sec_str}"

        leader_parts = [
            tag for tag in (row.get('rs_line_tag', ''), row.get('sector_alpha_tag', ''))
            if tag
        ]
        line_leader = f"-#  {' · '.join(leader_parts)}" if leader_parts else ""

        if row.get('is_vcp_setup'):
            line_3 = (
                f"-#  {row['setup_tag']} · EMA21 {row['ext_ema21']:+.1f}% · "
                f"年高 -{row['dist_high']:.0f}% · 5D量 {row['vol_dry_ratio']:.2f}x"
            )
        else:
            line_3 = (
                f"-#  {row['setup_tag']} · EMA21 {row['ext_ema21']:+.1f}% · "
                f"年高 -{row['dist_high']:.1f}% · {vol_label} {row['rel_vol']:.1f}x"
            )

        line_4 = (
            f"-#  止損 HK${row['stop_price']:.2f} (-{row['stop_pct']:.1f}%) · "
            f"1%風險倉 {row['pos_size']:.1f}%{earn_str}"
        )

        card_lines = [line_1, line_2]
        if line_leader:
            card_lines.append(line_leader)
        card_lines.extend([line_3, line_4])
        cards.append("\n".join(card_lines))

    return cards


def build_split_embeds(
    base_label, base_title, prefix_text, cards, color, suffix_text="", footer=None, timestamp=None
):
    """按完整卡片邊界自動拆分超過 3950 字元嘅 Embed，杜絕 Discord 4096 字元 400 報錯"""
    chunks = []
    current_parts = [prefix_text] if prefix_text else []

    for card in cards:
        candidate = "\n".join(current_parts + [card])
        if len(candidate) <= DISCORD_EMBED_DESC_LIMIT or not current_parts:
            current_parts.append(card)
        else:
            chunks.append("\n".join(current_parts))
            current_parts = [card]

    if current_parts:
        chunks.append("\n".join(current_parts))

    if suffix_text:
        if chunks and len(chunks[-1]) + len(suffix_text) + 2 <= DISCORD_EMBED_DESC_LIMIT:
            chunks[-1] = f"{chunks[-1]}\n\n{suffix_text}"
        else:
            chunks.append(suffix_text)

    built = []
    total = len(chunks)
    for i, desc in enumerate(chunks):
        part_tag = f" ({chr(97 + i)})" if total > 1 else ""
        embed = {
            "title": f"{base_title}{part_tag}",
            "description": desc[:4090],
            "color": color,
        }
        if i == total - 1:
            if footer:
                embed["footer"] = footer
            if timestamp:
                embed["timestamp"] = timestamp
        built.append((f"{base_label}{part_tag}", embed))
    return built


def get_discord_webhook_urls():
    """讀取所有已設定的 Discord Webhook URL（支援 DISCORD_WEBHOOK_URL / _2 / _URLS 及逗號或換行分隔）。"""
    env_keys = sorted(
        (k for k in os.environ if k.startswith('DISCORD_WEBHOOK_URL')),
        key=lambda k: (k != 'DISCORD_WEBHOOK_URL', k == 'DISCORD_WEBHOOK_URLS', k),
    )
    urls = []
    seen = set()
    for key in env_keys:
        raw_val = os.environ.get(key, '')
        for token in re.split(r'[\s,;]+', raw_val.strip()):
            if token and token not in seen:
                seen.add(token)
                urls.append(token)
    return urls


def send_single_embed(webhook_url, embed, label):
    payload = {"embeds": [embed]}
    for attempt in range(2):
        resp = requests.post(webhook_url, json=payload, timeout=30)
        if resp.status_code in (200, 204):
            print(f"✅ 成功發送：{label}")
            return
        elif resp.status_code == 429 and attempt == 0:
            wait = float(resp.json().get("retry_after", 2.0))
            time.sleep(wait + 0.5)
        else:
            raise RuntimeError(f"❌ [{label}] 發送失敗，狀態碼：{resp.status_code}, 回應：{resp.text}")


def build_discord_embeds(
    buy_df, watch_df, early_df, macro_header, macro_risk, trade_date,
    funnel_stats, prev_history, intraday_meta, perf_summary
):
    is_intraday = bool(intraday_meta.get('is_intraday_bar'))
    macro_mult = float(macro_risk['mult'])

    funnel_block = (
        f"### 🔍 港股強勢個股漏斗統計（HSI+HSCEI+HSTECH+11主題）\n"
        f"掃描 `{funnel_stats['universe_cnt']}` 檔 ➔ 入選 `{funnel_stats['trend_cnt']}` 檔 ➔ "
        f"🎯主買 `{funnel_stats['buy_cnt']}`｜⚠️觀察 `{funnel_stats['watch_cnt']}`｜🌱潛伏 `{funnel_stats['early_cnt']}`"
    )
    if funnel_stats.get('earnings_demoted_cnt', 0) > 0:
        funnel_block += (
            f"\n-# 🚨 已將 {funnel_stats['earnings_demoted_cnt']} 檔 ≤{EARNINGS_DEMOTE_DAYS} 日業績股移至觀察榜避雷"
        )
    if macro_mult < 1.0:
        funnel_block += (
            f"\n-# {macro_risk['emoji']} {macro_risk['label']}（{macro_risk['reason']}）："
            f"下方單股建議倉位已自動乘以 `{macro_mult:g}x`"
        )

    buy_cards = build_stock_card_list(buy_df, prev_history, trade_date, list_style='buy', is_intraday=is_intraday)
    watch_cards = build_stock_card_list(watch_df, prev_history, trade_date, list_style='watch', is_intraday=is_intraday)
    early_cards = build_stock_card_list(early_df, prev_history, trade_date, list_style='early', is_intraday=is_intraday)

    buy_sec_line = format_sector_distribution(buy_df)
    watch_sec_line = format_sector_distribution(watch_df)
    early_sec_line = format_sector_distribution(early_df)

    now_iso = datetime.now(timezone.utc).isoformat()

    if is_intraday:
        title_1 = f"⚡ [盤中 1/3] 港股強勢個股買入推薦 Top {len(buy_df)}（RS 80+）"
        title_2 = f"⚡ [盤中 2/3] 港股強勢龍頭觀察名單 Top {len(watch_df)}（乖離偏高 / 派發 / 業績避雷）"
        title_3 = f"⚡ [盤中 3/3] 港股早期轉勢／潛伏起漲 Top {len(early_df)}（RS {EARLY_RS_MIN}–{EARLY_RS_MAX} · 含低於 50MA）"
        color_1 = 1752220   # 青藍色：盤中即時
        footer_text = (
            f"⚡盤中即時({intraday_meta['hkt_time']}) • 經典3M-12M RS(63日下行波幅) • "
            f"倉位{macro_mult:g}x • 已扣除午休並按{intraday_meta['vol_progress_pct']}%進度換算預估量"
        )
    else:
        title_1 = f"🎯 [1/3] 港股強勢個股買入推薦 Top {len(buy_df)}（RS 80+）"
        title_2 = f"⚠️ [2/3] 港股強勢龍頭觀察名單 Top {len(watch_df)}（乖離偏高 / 派發 / 業績避雷）"
        title_3 = f"🌱 [3/3] 港股早期轉勢／潛伏起漲 Top {len(early_df)}（RS {EARLY_RS_MIN}–{EARLY_RS_MAX} · 含低於 50MA）"
        color_1 = 3066993   # 綠色：正式收市定稿
        footer_text = (
            f"港股數據日：{trade_date} • 經典3M-12M RS(63日下行波幅≥{RS_VOL_FLOOR_PCT:g}%) • "
            f"倉位{macro_mult:g}x • 1%風險定倉({ATR_MULTIPLIER:g}xATR)"
        )

    prefix_1 = (
        f"{macro_header}\n\n"
        f"{funnel_block}\n\n"
        f"### 🟢 優先買點排名（RS創高 / 板塊龍頭 / VCP共振）"
        + (f"\n{buy_sec_line}" if buy_sec_line else "")
    )
    prefix_2 = (
        f"-# 以下個股屬 RS 80+ 乖離偏高、近 3 日放量派發／下跌或 ≤{EARNINGS_DEMOTE_DAYS} 日業績避雷，建議等企穩先買"
        + (f"\n{watch_sec_line}" if watch_sec_line else "")
        + "\n"
    )
    prefix_3 = (
        f"-# 不限 50/200MA：企穩 EMA21（-{abs(BUY_ZONE_MIN_EXT):g}% 至 +{EARLY_BUY_MAX_EXT:g}% 且 EMA21 轉平向上）、"
        f"近 1M 跑贏恒指 ≥+{EARLY_MIN_EXCESS_1M_PCT:g}% 且止跌無派發嘅早期轉勢股"
        + (f"\n{early_sec_line}" if early_sec_line else "")
        + "\n"
    )

    embeds = []
    embeds.extend(build_split_embeds("Embed 1/3 優先買入推薦", title_1, prefix_1, buy_cards, color_1))
    embeds.extend(build_split_embeds("Embed 2/3 強勢龍頭觀察名單", title_2, prefix_2, watch_cards, 15844367))
    embeds.extend(
        build_split_embeds(
            "Embed 3/3 早期轉勢潛伏名單",
            title_3,
            prefix_3,
            early_cards,
            10181046,
            suffix_text=perf_summary,
            footer={"text": footer_text},
            timestamp=now_iso,
        )
    )
    return embeds


def send_to_discord(
    buy_df, watch_df, early_df, macro_header, macro_risk, trade_date,
    funnel_stats, prev_history, intraday_meta, perf_summary, dry_run=False
):
    embeds = build_discord_embeds(
        buy_df, watch_df, early_df, macro_header, macro_risk, trade_date,
        funnel_stats, prev_history, intraday_meta, perf_summary
    )

    if dry_run:
        print("\n" + "=" * 60)
        print("🧪 DRY-RUN 模式（不推送至 Discord，僅預覽生成的 Embed）")
        print("=" * 60)
        for label, embed in embeds:
            print(f"\n--- {label} | {embed['title']} (len={len(embed['description'])}) ---")
            print(embed['description'])
            if 'footer' in embed:
                print(f"[Footer] {embed['footer']['text']}")
        return

    webhook_urls = get_discord_webhook_urls()
    if not webhook_urls:
        raise RuntimeError("❌ 錯誤：未設定 DISCORD_WEBHOOK_URL 環境變數。")

    errors = []
    total_targets = len(webhook_urls)
    for target_idx, webhook_url in enumerate(webhook_urls, 1):
        target_tag = f" [Webhook {target_idx}/{total_targets}]" if total_targets > 1 else ""
        try:
            for idx, (label, embed) in enumerate(embeds):
                send_single_embed(webhook_url, embed, f"{label}{target_tag}")
                if idx < len(embeds) - 1:
                    time.sleep(0.8)
        except Exception as exc:
            err_msg = f"Webhook {target_idx}/{total_targets} 發送異常：{exc}"
            print(f"⚠️ {err_msg}")
            errors.append(err_msg)

    if errors:
        raise RuntimeError(" | ".join(errors))


# ==========================================
# 8. 主程式入口
# ==========================================
if __name__ == "__main__":
    dry_run_mode = (
        "--dry-run" in sys.argv
        or os.environ.get("DRY_RUN", "false").lower() == "true"
    )
    prev_history = load_previous_history()
    (
        buy_df, watch_df, early_df, macro_header, macro_risk, trade_date,
        funnel_stats, intraday_meta, perf_summary, retention_cutoff_date
    ) = run_stock_screener(prev_history=prev_history)
    send_to_discord(
        buy_df, watch_df, early_df, macro_header, macro_risk, trade_date,
        funnel_stats, prev_history, intraday_meta, perf_summary, dry_run=dry_run_mode
    )

    is_intraday_env = os.environ.get('IS_INTRADAY_RUN', 'false').lower() == 'true'
    if dry_run_mode:
        print("🧪 DRY-RUN 模式：已略過寫入 stock_history.json。")
    elif not is_intraday_env and not intraday_meta.get('is_intraday_bar'):
        save_current_history(
            buy_df, watch_df, early_df, trade_date, retention_cutoff_date=retention_cutoff_date
        )
    else:
        print("⚡ 盤中模式：已略過寫入 stock_history.json，保留正式收市排名紀錄。")
