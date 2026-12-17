# HK-Stock-RS-Bot

自動化港股強勢股選股與相對強弱（Relative Strength, RS）排名機器人（架構移植自 [`US-Stock-RS-Bot`](https://github.com/JamesssssW/US-Stock-RS-Bot)）。每日於港股開市、早市午休前、午後與收市後自動掃描港股核心股池，結合恒指大市風險濾網、11 大板塊等權重 RRG 輪動、買點型態與業績避雷，將三段式策略報告推送至 Discord。

## 核心功能

- **多維度港股掃描池**：自動抓取 Wikipedia 恒生指數（HSI）及恒生國企指數（HSCEI）成分股，並合併內建 11 大港股核心主題股池（科網平台、半導體硬件、新能源車、金融高息、創新藥醫療、新消費家電、黃金有色、油氣電訊公用、工業航運、地產物管、澳門博彩），附帶中文股名與富途牛牛直達連結。
- **經典 3M–12M RS 評分**：以近 3/6/9/12 個月相對恒生指數（`^HSI`）超額回報（權重 `40% / 20% / 20% / 20%`）除以近 63 日下行波動率（下限 `1.2%`），並以 `HK$2.0` 最低股價、`5,000 萬港元` 20 日均成交額及波幅門檻過濾仙股與橫盤死水股。
- **Top-Down 大市與板塊聯動**：
  - 監測 `^HSI`（50/200MA 與 20/60 日年化實際波幅）、`3033.HK`（南方恒生科技 50MA）與 `2828.HK`（恒生國企 50MA），於高風險市況自動套用四檔動態倉位係數（`1x / 0.75x / 0.5x / 0.25x`）。
  - 以各板塊成分股自建 **11 大等權重合成板塊指數**，計算標準化 RRG 象限、RS Line 52 週新高（`🔵RS先行創高`、`⚡RS創年高`）與個股相對板塊 1M/3M Alpha（`👑跑贏板塊`）。
- **港股午休盤中預估量換算**：自動扣除 `12:00–13:00` 午休 60 分鐘，按全日 330 分鐘 U 型成交量曲線換算預估量；盤中執行會自動保護，不覆寫正式收市紀錄。
- **三段式策略名單（Discord Embed）**：
  1. **🎯 優先買入推薦（Top 10）**：RS 80+、標準多頭排列、位於 EMA21 安全買點區（`-1%` 至 `+8%`）、VCP 縮量或縮量回踩企穩、近 3 日無重度機構派發。
  2. **⚠️ 強勢龍頭觀察名單（Top 10）**：RS 80+ 但乖離偏高、近期有派發放量或即將公佈業績。
  3. **🌱 早期轉勢／潛伏起漲（Top 10）**：RS 45–79、不限 50/200MA、企穩轉平向上 EMA21 且近 1 個月跑贏恒指 `≥ +3%`。
- **風控與歷史追蹤**：
  - 依 `1%` 單筆總資金風險及 `2x ATR` 止損計算建議倉位（單股上限 `15%`）。
  - 業績倒數 `≤ 5` 日自動移入觀察榜避雷並補位，`6–7` 日亮紅燈提醒。
  - 以 [`stock_history.json`](./stock_history.json) 追蹤近 30 個交易日上榜紀錄與近 20 日主買股 5D/10D 績效。

## 排程架構（Cloudflare Worker + GitHub Actions）

採用 Cloudflare Worker 單一 Cron Trigger（`40 1,3,5,8 * * mon-fri`）準時透過 `workflow_dispatch` 觸發 [`.github/workflows/stock_rank.yml`](./.github/workflows/stock_rank.yml)，港股全年固定 `Asia/Hong_Kong`（UTC+8）無冬夏令切換：

| 時段 | UTC 時間 | 澳門／香港時間（HKT） | 模式說明 |
| :--- | :--- | :--- | :--- |
| **港股開市** | `01:40` | `09:40` | 盤中即時（換算預估量，不寫入歷史檔） |
| **早市午休前** | `03:40` | `11:40` | 盤中即時（換算預估量，不寫入歷史檔） |
| **港股午後** | `05:40` | `13:40` | 盤中即時（扣除午休換算預估量，不寫入歷史檔） |
| **收市定稿** | `08:40` | `16:40` | 正式收市排名並更新 `stock_history.json` |

詳細 Cloudflare Worker 部署步驟請見 [`cloudflare-worker/README.md`](./cloudflare-worker/README.md)。

## GitHub Secrets 設定

前往 GitHub Repo 的 **Settings → Secrets and variables → Actions** 設定：

- `DISCORD_WEBHOOK_URL`（必填）：主要 Discord 頻道 Webhook 網址。
- `DISCORD_WEBHOOK_URL_2`（選填）：第 2 個 Discord 頻道 Webhook 網址。
- `DISCORD_WEBHOOK_URLS`（選填）：亦可一次填入多條 Webhook 網址（以逗號、分號或換行分隔）。

## 本地執行與測試

```bash
pip install -r requirements.txt

# 乾跑預覽（不推送 Discord、不寫入 stock_history.json）
python main.py --dry-run

# 正式推送至 Discord
export DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
python main.py
```

## 專案結構

- [`main.py`](./main.py)：港股選股模型、大市／合成板塊濾網、業績檢查、Discord 報表生成與推送主程式。
- [`stock_history.json`](./stock_history.json)：近 30 個交易日上榜與績效追蹤紀錄。
- [`requirements.txt`](./requirements.txt)：Python 依賴套件。
- [`.github/workflows/stock_rank.yml`](./.github/workflows/stock_rank.yml)：GitHub Actions 工作流程。
- [`cloudflare-worker/`](./cloudflare-worker/)：Cloudflare Worker 準時排程器與設定指南。
