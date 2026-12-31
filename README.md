# HK-Stock-RS-Bot

自動化機構級港股強勢股選股與相對強弱（Relative Strength, RS）多因子系統（與 [`US-Stock-RS-Bot`](https://github.com/JamesssssW/US-Stock-RS-Bot) 同步升級至 **方案 C** 並針對港股微觀結構深度調校）。結合 **70% Minervini SEPA 動能 ＋ 30% 高 Sharpe 殘差品質與高息防守 ＋ 大市自適應**、多維港股大市濾網（含內部廣度、盈富／恒科 IBD 派發日與 USD/CNY 匯率壓力）、11 大穩健合成板塊 RRG、ATR 標準化買點、多因子基本面／股息率／PEAD 業績驚喜與組合級相關性去重（徹底根治六大內銀霸榜問題），將三段式策略報告推送至 Discord。

## 核心升級架構（方案 C · P0 + P1 + P2）

- **港股核心監控池（含快取回退保護）**：自動抓取 Wikipedia 恒生指數（HSI）及恒生國企指數（HSCEI），合併內建 **11 大港股主題價值鏈**（標註上游／中游／下游與純度），附中文股名與 5 位補零富途牛牛直連。
- **方案 C 機構級 RS 評分（[screener/factors.py](./screener/factors.py)）**：
  - `3M / 6M / 9M / 12-1M` 相對 `^HSI` 對數超額報酬橫截面 Winsorized Z-Score（真實 `40/20/20/20` 方差權重，徹底消除負值反轉與低波內銀霸榜）。
  - 結合向量化市場模型 **殘差動能（Residual Momentum）＋ FIP 趨勢連續性 ＋ Clenow $R^2$**。
  - **港股大市自適應權重**：全多頭 `70% SEPA / 30% 高Sharpe`（進攻科網、晶片、創新藥、新消費）→ 輕度警戒 `55/45` → 中度／空頭警戒自動轉向 `40/60`（偏向高息現金牛與抗跌複利股），卡片標註 `🔥SEPA強攻`、`⚖️高Sharpe穩健` 或 `💎雙棲龍頭`。
- **Top-Down 港股多維大市與穩健合成板塊**：
  - 監測 `^HSI`（50/200MA 與 20D/60D 波幅）、`3033.HK`（恒生科技）、`2828.HK`（國企）、**全市場內部廣度（>50MA / >200MA / 新高新低）**、**盈富 `2800.HK` & 恒科 `3033.HK` 25 日 IBD 派發日**與 **USD/CNY（`CNY=X`）人民幣匯率壓力**。
  - 11 大合成板塊指數升級為「50% 中位數 + 50% 截尾等權均值」抗極端值設計，計算 RRG 與 1M/3M 板塊 Alpha。
- **港股 ATR 標準化買點與午休 U 型量能曲線**：
  - 買點區改為距 EMA21 `-0.5` 至 `+2.5 ATR`、ATR 標準化派發日、攔截高開低走放量墓碑線。
  - 新增**相對大市（`2800.HK`）縮量 VCP**（剔除節前假縮量）、**口袋支點（Pocket Pivot）**、**20D 真箱體突破**與 **50 日吸籌量比（Up/Down Vol）**。
  - 盤中自動扣除 `12:00–13:00` 午休並按港股 330 分鐘分段 U 型曲線換算預估量（嚴格使用前 20 日均量基準，不污染均量）。
- **港股專屬多因子基本面、股息率與主題價值鏈（[screener/fundamentals.py](./screener/fundamentals.py)、[screener/thematic.py](./screener/thematic.py)）**：
  - 併發抓取入圍候選股營收／盈利增速、ROE、FCF Margin、P/E、P/B、**港股股息率（`息X.X%`）**與 **PEAD 業績驚喜**，自動標示基本面紅旗（`🚩`）。
  - 自動偵測主線確認（龍頭進觀察榜）的熱門主題，並高亮同價值鏈的 **`🔗二階受惠`** 補漲標的。
- **組合級風控與交易閉環（[screener/risk.py](./screener/risk.py)、[screener/performance.py](./screener/performance.py)）**：
  - **結構＋ATR 混合止損** 與 `1%` 風險定倉；Top 10 主買實施 **60 日相關性上限（≤ 0.75）** 與 **單一板塊上限（≤ 3 檔）**（根治六大內銀同時霸佔 Top 10），附帶昨日留存換手緩衝。
  - 業績避雷按**香港交易日**計算（`≤ 5` 交易日自動避雷，`early` 業績股不污染 RS 80+ 觀察榜）。
  - 內建 **近 15 日主買持倉止損／破 EMA21／+2R 止盈警示**，以及 **次日開盤＋20bps（含 0.1% 港股印花稅與滑點）＋跳空穿損＋超額 Alpha vs ^HSI＋Expectancy (R)＋MFE/MAE** 實盤歸因。
  - 嚴格限定只有 `收市定稿` 才寫入 [`stock_history.json`](./stock_history.json) 並於寫入前徹底清除同日舊紀錄。

## 排程架構（Cloudflare Worker + GitHub Actions）

| 時段 | UTC 時間 | 澳門／香港時間（HKT） | 模式說明 |
| :--- | :--- | :--- | :--- |
| **港股開市** | `01:40` | `09:40` | 盤中即時（U 型曲線預估量，不寫入歷史檔） |
| **早市午休前** | `03:40` | `11:40` | 盤中即時（U 型曲線預估量，不寫入歷史檔） |
| **港股午後** | `05:40` | `13:40` | 盤中即時（扣除午休換算預估量，不寫入歷史檔） |
| **收市定稿** | `08:40` | `16:40` | 正式收市排名並更新 `stock_history.json` |

## 本地執行與測試

```bash
pip install -r requirements.txt

# 乾跑預覽（完整選股＋列印 Discord 預覽，不推送、不改寫歷史檔）
python main.py --dry-run

# 正式推送至 Discord
export DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
python main.py

# 執行單元測試
pytest -v
```
