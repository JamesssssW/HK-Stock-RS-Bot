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

export function buildDispatchTargets(env, sessionLabel) {
  const targets = [
    {
      label: "HK-Stock-RS-Bot",
      owner: env.GITHUB_OWNER || "JamesssssW",
      repo: env.GITHUB_REPO || "HK-Stock-RS-Bot",
      workflow: env.GITHUB_WORKFLOW || "stock_rank.yml",
      ref: env.GITHUB_REF || "main",
      inputs: {
        session_label: sessionLabel,
      },
    },
  ];

  // 收市定稿（HKT 16:40）同時觸發 HK-EMA-Cross-Scan 的日線掃描（傳 force_send="false" 保留假期防重複機制）
  if (sessionLabel === "收市定稿") {
    targets.push({
      label: "HK-EMA-Cross-Scan (1D)",
      owner: env.EMA_CROSS_OWNER || env.GITHUB_OWNER || "JamesssssW",
      repo: env.EMA_CROSS_REPO || "HK-EMA-Cross-Scan",
      workflow: env.EMA_CROSS_WORKFLOW || "ema_alert_1d.yml",
      ref: env.EMA_CROSS_REF || "main",
      inputs: {
        force_send: "false",
      },
    });
  }

  return targets;
}

async function dispatchGitHubWorkflow(token, target) {
  const url = `https://api.github.com/repos/${target.owner}/${target.repo}/actions/workflows/${target.workflow}/dispatches`;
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
      ref: target.ref,
      inputs: target.inputs,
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

    const token = (env.GITHUB_TOKEN || "").trim();
    if (!token) {
      const err = new Error("Missing GITHUB_TOKEN secret in Cloudflare Worker.");
      const alertText = [
        "🚨 **HK-Stock-RS-Bot 外部排程觸發失敗**",
        `時段：\`${sessionLabel}\`（Cron：\`${controller.cron}\`）`,
        `錯誤：\`${err.message}\``,
        "請檢查 Cloudflare Worker 的 `GITHUB_TOKEN` 設定。",
      ].join("\n");
      await notifyDiscordError(env, alertText);
      throw err;
    }

    const targets = buildDispatchTargets(env, sessionLabel);
    console.log(
      `Dispatching ${targets.length} workflow(s) for "${sessionLabel}" (cron="${controller.cron}") at ${now.toISOString()}`
    );

    const results = await Promise.allSettled(
      targets.map(async (target) => {
        await dispatchGitHubWorkflow(token, target);
        console.log(`Successfully dispatched ${target.owner}/${target.repo}/${target.workflow} for "${sessionLabel}".`);
        return target;
      })
    );

    const failures = [];
    results.forEach((res, idx) => {
      if (res.status === "rejected") {
        const target = targets[idx];
        const reason = res.reason instanceof Error ? res.reason.message : String(res.reason);
        console.error(`Workflow dispatch failed for ${target.owner}/${target.repo}/${target.workflow}:`, res.reason);
        failures.push(`- \`${target.owner}/${target.repo}\` (\`${target.workflow}\`): \`${reason}\``);
      }
    });

    if (failures.length > 0) {
      const alertText = [
        "🚨 **hk-stock-rs-scheduler 外部排程觸發失敗**",
        `時段：\`${sessionLabel}\`（Cron：\`${controller.cron}\`）`,
        ...failures,
        "請檢查 Cloudflare Worker 的 `GITHUB_TOKEN` 是否已授權上述 Repo 的 `Actions: Read and write` 權限。",
      ].join("\n");
      await notifyDiscordError(env, alertText);
      throw new Error(`Failed to dispatch ${failures.length}/${targets.length} workflow(s).`);
    }
  },
};
