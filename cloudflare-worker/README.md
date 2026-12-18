# Cloudflare Worker 準時排程設定指南（港股版）

此 Worker 用於取代不穩定的 GitHub Actions 原生 `schedule`，透過準時運作的 Cloudflare Cron Triggers 呼叫 GitHub `workflow_dispatch` API，讓港股報表即時啟動並推送到 Discord。

## 設計亮點
- **僅用 1 個 Cron Trigger**（配合 `Sector-RS_Bot` 2 個 + `US-Stock-RS-Bot` 1 個，帳號合計 **4 / 5**，仍在 Cloudflare 免費版上限內）：
  - `40 1,3,5,8 * * mon-fri`（港股全年固定 `Asia/Hong_Kong` UTC+8，無冬夏令切換，零多餘 skip）：
    - `01:40 UTC`：澳門／香港時間 **09:40（港股開市）**
    - `03:40 UTC`：澳門／香港時間 **11:40（早市午休前）**
    - `05:40 UTC`：澳門／香港時間 **13:40（港股午後）**
    - `08:40 UTC`：澳門／香港時間 **16:40（收市定稿）** — 同時觸發 `HK-Stock-RS-Bot/stock_rank.yml` 與 `HK-EMA-Cross-Scan/ema_alert_1d.yml`
- **失敗告警**：若呼叫 GitHub API 失敗（例如 Token 過期或缺少某個 Repo 權限），會立即透過 `DISCORD_WEBHOOK_URL`（及 `_2` / `_URLS`）發送告警，且兩個 Repo 彼此獨立觸發、互不阻塞。

---

## 第一步：設定 GitHub Fine-grained Token
1. 前往 GitHub：**Settings → Developer settings → Personal access tokens → Fine-grained tokens**。
2. 你可以選擇以下其中一種方式：
   - **共用現有 Token（最方便）**：編輯原本給 Cloudflare 用的 Token，在 **Repository access** 同時勾選 `JamesssssW/HK-Stock-RS-Bot` 與 `JamesssssW/HK-EMA-Cross-Scan`（保留 **Actions: Read and write** 權限）。
   - **建立新 Token**：Generate new token → **Only select repositories** 同時勾選 `JamesssssW/HK-Stock-RS-Bot` 與 `JamesssssW/HK-EMA-Cross-Scan` → **Repository permissions** 將 **Actions** 設為 **Read and write**。
3. 複製 Token（`github_pat_...`）。

---

## 第二步：部署 Cloudflare Worker

### 方法 A：Cloudflare 原生綁定 GitHub Repo（最推薦，之後改 code 自動部署）
1. 登入 [Cloudflare Dashboard](https://dash.cloudflare.com/) → **Workers & Pages** → **Create → Continue with GitHub**。
2. Repository 選擇 **`JamesssssW/HK-Stock-RS-Bot`**，並按以下設定填寫：
   - **Production branch**：`main`
   - **Root directory**：`cloudflare-worker`
   - **Build command**：*(留空)*
   - **Deploy command**：`npx wrangler deploy`
   - **Build watch paths（Include paths）**：先刪走預設的 `*`，改填 `cloudflare-worker/**`（**關鍵**：防止每日 `stock_history.json` 自動 commit 觸發多餘重建）
   - **Branch control → Preview builds**：關閉（排程 Worker 不需要 PR Preview）
3. 按 **Save and Deploy**。之後只要 `cloudflare-worker/` 內有更新並合併至 `main`，Cloudflare 就會自動部署。
4. 前往該 Worker → **Settings → Variables and Secrets** 新增：
   - Secret：`GITHUB_TOKEN` = 你的 GitHub Fine-grained PAT（需有 `Actions: Read and write`）
   - （選填）Secret：`DISCORD_WEBHOOK_URL`（及 `DISCORD_WEBHOOK_URL_2`）= 失敗告警用 Discord Webhook

### 方法 B：使用 Wrangler CLI 部署
```bash
cd cloudflare-worker
npx wrangler login
npx wrangler deploy
npx wrangler secret put GITHUB_TOKEN
npx wrangler secret put DISCORD_WEBHOOK_URL
```

---

## 第三步：測試驗證
1. 先在 GitHub Actions 頁面手動按一次 **Run workflow** 確認 Discord 推送與 `stock_history.json` 正常運作。
2. 之後可於 Cloudflare Worker 的 **Logs / Cron Events** 查看每次準時觸發記錄。
   - 若於非目標時間在 Cloudflare 手動點 **Trigger Cron**，日誌會安全顯示 `Skipped ... (outside target slots)`，屬正常現象。
