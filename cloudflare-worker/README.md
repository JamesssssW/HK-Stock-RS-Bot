# `hk-market-scheduler` — 港股統一排程 Cloudflare Worker

此 Worker 統一負責所有港股 GitHub Actions Bot 的準時排程（取代不穩定的 GitHub 原生 `schedule`），僅使用 **1 個 Cron Trigger**（與美股 `us-market-scheduler` 合計僅 **2 / 5**，遠低於 Cloudflare 免費版上限）。

## 統管 Repo 與排程時間表（全年固定 `Asia/Hong_Kong` UTC+8）

單一 Cron：`5,20,30,40 1,2,3,5,8,13 * * mon-sat`

| 港澳時間 (HKT) | UTC | 星期 | 目標 Repo | Workflow | 傳入參數 |
|---|---|---|---|---|---|
| **09:05** | `01:05` | 週一至五 | `hk-market-brief-bot` | `hk_premarket.yml` | `dry_run=false`, `force=false`, `include_sources=true` |
| **09:40** | `01:40` | 週一至五 | `HK-Stock-RS-Bot` | `stock_rank.yml` | `session_label="港股開市"` |
| **11:40** | `03:40` | 週一至五 | `HK-Stock-RS-Bot` | `stock_rank.yml` | `session_label="早市午休前"` |
| **13:40** | `05:40` | 週一至五 | `HK-Stock-RS-Bot` | `stock_rank.yml` | `session_label="港股午後"` |
| **16:20** | `08:20` | 週一至五 | `hk-market-brief-bot` | `hk_aftermarket.yml` | `dry_run=false`, `force=false` |
| **16:40** | `08:40` | 週一至五 | `HK-Stock-RS-Bot`<br>`HK-EMA-Cross-Scan` | `stock_rank.yml`<br>`ema_alert_1d.yml` | `session_label="收市定稿"`<br>`force_send="false"` |
| **21:05** | `13:05` | 週一至六 | `hkex-disclosure-bot` | `daily_hkex_digest.yml` | `dry_run=false` |
| **10:30** | `02:30` | 週六 | `HK-EMA-Cross-Scan` | `weekly_backtest.yml` | `lookback_days="90"` |

---

## 第一步：設定 GitHub Fine-grained Token (`GITHUB_TOKEN`)
1. 前往 GitHub：**Settings → Developer settings → Personal access tokens → Fine-grained tokens**。
2. 編輯或新建 Token，在 **Repository access → Only select repositories** 同時勾選以下 **4 個港股 Repo**：
   - `JamesssssW/HK-Stock-RS-Bot`
   - `JamesssssW/HK-EMA-Cross-Scan`
   - `JamesssssW/hk-market-brief-bot`
   - `JamesssssW/hkex-disclosure-bot`
3. **Repository permissions**：將 **Actions** 設為 **Read and write**（其餘 No access）。

---

## 第二步：Cloudflare Dashboard 改名與綁定（重要順序）
> ⚠️ **防止 Workers Builds 名稱衝突**：如果 Cloudflare 上原本已有 `hk-stock-rs-scheduler`，請**先在 Dashboard 將它改名為 `hk-market-scheduler`**（Settings → Worker name → Rename），再合併此 PR，即可保留原有 Secrets 並自動部署。

若為首次建立：
1. 登入 [Cloudflare Dashboard](https://dash.cloudflare.com/) → **Workers & Pages** → **Create → Continue with GitHub**。
2. 選擇 **`JamesssssW/HK-Stock-RS-Bot`**，並填寫：
   - **Worker name**：`hk-market-scheduler`
   - **Production branch**：`main`
   - **Root directory**：`cloudflare-worker`
   - **Build command**：*(留空)*
   - **Deploy command**：`npx wrangler deploy`
   - **Build watch paths（Include paths）**：刪走預設 `*`，改填 `cloudflare-worker/**`
   - **Preview builds**：關閉
3. 前往 **Settings → Variables and Secrets** 新增：
   - Secret：`GITHUB_TOKEN`（上述 3 個港股 Repo 的 Fine-grained PAT）
   - Secret（建議必填）：`DISCORD_WEBHOOK_URL`（呼叫 GitHub API 失敗時告警用）
