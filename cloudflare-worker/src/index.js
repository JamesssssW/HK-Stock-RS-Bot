function getZonedParts(date, timeZone) {
  const formatter = new Intl.DateTimeFormat("en-US", {
    timeZone,
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const parts = {};
  for (const part of formatter.formatToParts(date)) {
    if (part.type !== "literal") {
      parts[part.type] = part.value;
    }
  }
  return {
    weekday: parts.weekday,
    hour: Number(parts.hour),
    minute: Number(parts.minute),
  };
}

/**
 * 根據當前香港時間（Asia/Hong_Kong，全年 UTC+8 無冬夏令）判斷是否處於目標排程時段，
 * 並回傳對應的 session_label。若非目標時段，回傳 null 略過。
 */
export function resolveSessionLabel(_cron, now = new Date()) {
  const hkt = getZonedParts(now, "Asia/Hong_Kong");
  if (hkt.weekday === "Sat" || hkt.weekday === "Sun") {
    return null;
  }

  if (hkt.minute < 35 || hkt.minute > 45) {
    return null;
  }

  if (hkt.hour === 9) {
    return "港股開市";
  }

  if (hkt.hour === 11) {
    return "早市午休前";
  }

  if (hkt.hour === 13) {
    return "港股午後";
  }

  if (hkt.hour === 16) {
    return "收市定稿";
  }

  return null;
}

async function notifyDiscordError(env, message) {
  const rawList = [
    env.DISCORD_WEBHOOK_URL || "",
    env.DISCORD_WEBHOOK_URL_2 || "",
    env.DISCORD_WEBHOOK_URLS || "",
  ];
  const urls = Array.from(
    new Set(
      rawList
        .flatMap((v) => String(v).trim().split(/[\s,;]+/))
        .filter(Boolean)
    )
  );
  if (urls.length === 0) {
    return;
  }

  await Promise.allSettled(
    urls.map(async (webhookUrl) => {
      try {
        await fetch(webhookUrl, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ content: message }),
        });
      } catch (err) {
        console.error("Failed to send Discord error alert:", err);
      }
    })
  );
}

async function dispatchGitHubWorkflow(env, sessionLabel) {
  const owner = env.GITHUB_OWNER || "JamesssssW";
  const repo = env.GITHUB_REPO || "HK-Stock-RS-Bot";
  const workflow = env.GITHUB_WORKFLOW || "stock_rank.yml";
  const ref = env.GITHUB_REF || "main";
  const token = (env.GITHUB_TOKEN || "").trim();

  if (!token) {
    throw new Error("Missing GITHUB_TOKEN secret in Cloudflare Worker.");
  }

  const url = `https://api.github.com/repos/${owner}/${repo}/actions/workflows/${workflow}/dispatches`;
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      "Accept": "application/vnd.github+json",
      "Authorization": `Bearer ${token}`,
      "User-Agent": "HK-Stock-RS-Bot-Cloudflare-Scheduler",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      ref,
      inputs: {
        session_label: sessionLabel,
      },
    }),
  });

  if (!resp.ok) {
    const body = (await resp.text()).slice(0, 400);
    throw new Error(`GitHub API HTTP ${resp.status}: ${body}`);
  }
}

export default {
  async fetch() {
    return new Response(
      JSON.stringify({ ok: true, service: "hk-stock-rs-scheduler" }),
      {
        status: 200,
        headers: { "Content-Type": "application/json; charset=utf-8" },
      }
    );
  },

  async scheduled(controller, env) {
    const now = new Date(controller.scheduledTime || Date.now());
    const sessionLabel = resolveSessionLabel(controller.cron, now);

    if (!sessionLabel) {
      console.log(`Skipped cron="${controller.cron}" at ${now.toISOString()} (outside target slots).`);
      return;
    }

    console.log(`Dispatching workflow for "${sessionLabel}" (cron="${controller.cron}") at ${now.toISOString()}`);

    try {
      await dispatchGitHubWorkflow(env, sessionLabel);
      console.log(`Successfully dispatched GitHub workflow for "${sessionLabel}".`);
    } catch (err) {
      console.error("Workflow dispatch failed:", err);
      const alertText = [
        "🚨 **HK-Stock-RS-Bot 外部排程觸發失敗**",
        `時段：\`${sessionLabel}\`（Cron：\`${controller.cron}\`）`,
        `錯誤：\`${err.message}\``,
        "請檢查 Cloudflare Worker 的 `GITHUB_TOKEN` 權限或有效期。",
      ].join("\n");
      await notifyDiscordError(env, alertText);
      throw err;
    }
  },
};
