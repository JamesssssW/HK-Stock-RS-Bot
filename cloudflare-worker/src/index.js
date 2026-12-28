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

function isTruthy(value, defaultValue = true) {
  if (value === undefined || value === null || String(value).trim() === "") {
    return defaultValue;
  }
  return String(value).trim().toLowerCase() === "true";
}

/**
 * 根據當前香港時間（Asia/Hong_Kong，全年 UTC+8 無冬夏令）決定今輪 Cron 應觸發的港股 Workflow 清單。
 * 配合單一 Cron（5,20,30,40 1,2,3,4,5,8,13 * * mon-sat）運作，非目標時段回傳空陣列略過：
 * - 週一至五 09:05 HKT → hk-market-brief-bot / hk_premarket.yml
 * - 週一至五 09:40 HKT → HK-Stock-RS-Bot / stock_rank.yml (港股開市)
 * - 週一至五 11:40 HKT → HK-Stock-RS-Bot / stock_rank.yml (早市午休前)
 * - 週一至五 12:05 HKT → hk-market-brief-bot / hk_midday.yml (港股午盤)
 * - 週一至五 13:40 HKT → HK-Stock-RS-Bot / stock_rank.yml (港股午後)
 * - 週一至五 16:20 HKT → hk-market-brief-bot / hk_aftermarket.yml
 * - 週一至五 16:40 HKT → HK-Stock-RS-Bot / stock_rank.yml (收市定稿) + HK-EMA-Cross-Scan / ema_alert_1d.yml
 * - 週一至六 21:05 HKT → hkex-disclosure-bot / daily_hkex_digest.yml (港交所披露易每日重點公告)
 * - 週六     10:30 HKT → HK-EMA-Cross-Scan / weekly_backtest.yml
 */
export function resolveScheduledTargets(env = {}, now = new Date()) {
  const hkt = getZonedParts(now, "Asia/Hong_Kong");
  const owner = env.GITHUB_OWNER || "JamesssssW";
  const targets = [];

  if (hkt.weekday === "Sun") {
    return targets;
  }

  // 週一至六 21:05 HKT（13:05 UTC，窗口 3..10，避開 :00 Cron）：港交所披露易每日重點公告（週六可補抓週五 21:05 後盤後公告，無新公告不發訊）
  if (hkt.hour === 21 && hkt.minute >= 3 && hkt.minute <= 10) {
    targets.push({
      label: "hkex-disclosure-bot 港交所披露易每日公告 (HKT 21:05)",
      owner: env.HKEX_DISCLOSURE_OWNER || owner,
      repo: env.HKEX_DISCLOSURE_REPO || "hkex-disclosure-bot",
      workflow: env.HKEX_DISCLOSURE_WORKFLOW || "daily_hkex_digest.yml",
      ref: env.HKEX_DISCLOSURE_REF || "main",
      inputs: {
        dry_run: "false",
      },
    });
    return targets;
  }

  // 週六 10:30 HKT（02:30 UTC）：港股 EMA 週末回測
  if (hkt.weekday === "Sat") {
    if (hkt.hour === 10 && hkt.minute >= 25 && hkt.minute <= 35) {
      targets.push({
        label: "HK-EMA-Cross-Scan 週末回測 (HKT Sat 10:30)",
        owner: env.HK_EMA_OWNER || owner,
        repo: env.HK_EMA_REPO || "HK-EMA-Cross-Scan",
        workflow: env.HK_EMA_WORKFLOW_BACKTEST || "weekly_backtest.yml",
        ref: env.HK_EMA_REF || "main",
        inputs: {
          lookback_days: String(env.HK_EMA_BACKTEST_LOOKBACK_DAYS || "90"),
        },
      });
    }
    return targets;
  }

  // 週一至五 09:05 HKT（窗口 3..10，避開 :00 Cron）：港股盤前速報
  if (hkt.hour === 9 && hkt.minute >= 3 && hkt.minute <= 10) {
    const includeSources = isTruthy(env.HK_BRIEF_INCLUDE_SOURCES, true);
    targets.push({
      label: "hk-market-brief-bot 港股盤前 (HKT 09:05)",
      owner: env.HK_BRIEF_OWNER || owner,
      repo: env.HK_BRIEF_REPO || "hk-market-brief-bot",
      workflow: env.HK_BRIEF_WORKFLOW_PREMARKET || "hk_premarket.yml",
      ref: env.HK_BRIEF_REF || "main",
      inputs: {
        dry_run: "false",
        force: "false",
        include_sources: includeSources ? "true" : "false",
      },
    });
    return targets;
  }

  // 週一至五 12:05 HKT（窗口 3..10，避開 :00 Cron）：港股午盤速報
  if (hkt.hour === 12 && hkt.minute >= 3 && hkt.minute <= 10) {
    targets.push({
      label: "hk-market-brief-bot 港股午盤 (HKT 12:05)",
      owner: env.HK_BRIEF_OWNER || owner,
      repo: env.HK_BRIEF_REPO || "hk-market-brief-bot",
      workflow: env.HK_BRIEF_WORKFLOW_MIDDAY || "hk_midday.yml",
      ref: env.HK_BRIEF_REF || "main",
      inputs: {
        dry_run: "false",
        force: "false",
      },
    });
    return targets;
  }

  // 週一至五 16:15 HKT（窗口 14..17，避開 16:20 盤後速報）：HK-Volume-Anomaly-Bot 收市定稿
  if (hkt.hour === 16 && hkt.minute >= 14 && hkt.minute <= 17) {
    targets.push({
      label: "HK-Volume-Anomaly-Bot 港股收市定稿 (HKT 16:15)",
      owner: env.HK_VOL_OWNER || owner,
      repo: env.HK_VOL_REPO || "HK-Volume-Anomaly-Bot",
      workflow: env.HK_VOL_WORKFLOW || "hk_volume_scan.yml",
      ref: env.HK_VOL_REF || "main",
      inputs: {
        mode: "close",
        force_send: "false",
        dry_run: "false",
      },
    });
    return targets;
  }

  // 週一至五 16:20 HKT（窗口 18..24，與 16:15 隔離）：港股盤後速報
  if (hkt.hour === 16 && hkt.minute >= 18 && hkt.minute <= 24) {
    targets.push({
      label: "hk-market-brief-bot 港股盤後 (HKT 16:20)",
      owner: env.HK_BRIEF_OWNER || owner,
      repo: env.HK_BRIEF_REPO || "hk-market-brief-bot",
      workflow: env.HK_BRIEF_WORKFLOW_AFTERMARKET || "hk_aftermarket.yml",
      ref: env.HK_BRIEF_REF || "main",
      inputs: {
        dry_run: "false",
        force: "false",
      },
    });
    return targets;
  }

  // 週一至五 :40（窗口 38..43，與 :45 雷達嚴格隔離）：HK-Stock-RS-Bot + 16:40 加觸發 HK-EMA-Cross-Scan (1D)
  if (hkt.minute >= 38 && hkt.minute <= 43) {
    const rsSessionByHour = {
      9: "港股開市",
      11: "早市午休前",
      13: "港股午後",
      16: "收市定稿",
    };
    const sessionLabel = rsSessionByHour[hkt.hour];
    if (sessionLabel) {
      targets.push({
        label: `HK-Stock-RS-Bot (${sessionLabel})`,
        owner: env.HK_RS_OWNER || owner,
        repo: env.HK_RS_REPO || env.GITHUB_REPO || "HK-Stock-RS-Bot",
        workflow: env.HK_RS_WORKFLOW || env.GITHUB_WORKFLOW || "stock_rank.yml",
        ref: env.HK_RS_REF || env.GITHUB_REF || "main",
        inputs: {
          session_label: sessionLabel,
        },
      });

      if (sessionLabel === "收市定稿") {
        targets.push({
          label: "HK-EMA-Cross-Scan (1D 收市)",
          owner: env.HK_EMA_OWNER || env.EMA_CROSS_OWNER || owner,
          repo: env.HK_EMA_REPO || env.EMA_CROSS_REPO || "HK-EMA-Cross-Scan",
          workflow: env.HK_EMA_WORKFLOW_1D || env.EMA_CROSS_WORKFLOW || "ema_alert_1d.yml",
          ref: env.HK_EMA_REF || env.EMA_CROSS_REF || "main",
          inputs: {
            force_send: "false",
          },
        });
      }
    }
  }

  // 週一至五 港股開市頭 15m/30m ＋ 早／午市量能異動雷達：
  // 早市：09:45 (45..48)、10:00 (0..4)、10:30 (28..33)、11:00 (0..4)、11:30 (28..33)
  // 午市：13:15 (14..17)、13:45 (45..48)、14:15 (14..17)、14:45 (45..48)、15:15 (14..17)、15:45 (45..48)
  const isHkVolIntraday =
    (hkt.hour === 9 && hkt.minute >= 45 && hkt.minute <= 48) ||
    ((hkt.hour === 10 || hkt.hour === 11) &&
      ((hkt.minute >= 0 && hkt.minute <= 4) || (hkt.minute >= 28 && hkt.minute <= 33))) ||
    ((hkt.hour === 13 || hkt.hour === 14 || hkt.hour === 15) &&
      ((hkt.minute >= 14 && hkt.minute <= 17) || (hkt.minute >= 45 && hkt.minute <= 48)));

  if (isHkVolIntraday) {
    targets.push({
      label: `HK-Volume-Anomaly-Bot 盤中雷達 (HKT ${String(hkt.hour).padStart(2, "0")}:${String(hkt.minute).padStart(2, "0")})`,
      owner: env.HK_VOL_OWNER || owner,
      repo: env.HK_VOL_REPO || "HK-Volume-Anomaly-Bot",
      workflow: env.HK_VOL_WORKFLOW || "hk_volume_scan.yml",
      ref: env.HK_VOL_REF || "main",
      inputs: {
        mode: "intraday",
        force_send: "false",
        dry_run: "false",
      },
    });
  }

  return targets;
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
        console.error(JSON.stringify({ event: "discord_alert_error", error: String(err) }));
      }
    })
  );
}

async function dispatchGitHubWorkflow(token, target) {
  const url = `https://api.github.com/repos/${target.owner}/${target.repo}/actions/workflows/${target.workflow}/dispatches`;
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      "Accept": "application/vnd.github+json",
      "Authorization": `Bearer ${token}`,
      "User-Agent": "hk-market-scheduler-cf-worker",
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
  async fetch(_request, env) {
    return new Response(
      JSON.stringify({
        ok: true,
        service: "hk-market-scheduler",
        repos: [
          `${env.GITHUB_OWNER || "JamesssssW"}/${env.HK_RS_REPO || "HK-Stock-RS-Bot"}`,
          `${env.GITHUB_OWNER || "JamesssssW"}/${env.HK_EMA_REPO || "HK-EMA-Cross-Scan"}`,
          `${env.GITHUB_OWNER || "JamesssssW"}/${env.HK_BRIEF_REPO || "hk-market-brief-bot"}`,
          `${env.GITHUB_OWNER || "JamesssssW"}/${env.HKEX_DISCLOSURE_REPO || "hkex-disclosure-bot"}`,
          `${env.GITHUB_OWNER || "JamesssssW"}/${env.HK_VOL_REPO || "HK-Volume-Anomaly-Bot"}`,
        ],
      }),
      {
        status: 200,
        headers: { "Content-Type": "application/json; charset=utf-8" },
      }
    );
  },

  async scheduled(controller, env) {
    const now = new Date(controller.scheduledTime || Date.now());
    const targets = resolveScheduledTargets(env, now);

    if (targets.length === 0) {
      console.log(
        JSON.stringify({
          event: "cron_skipped",
          service: "hk-market-scheduler",
          cron: controller.cron,
          at: now.toISOString(),
        })
      );
      return;
    }

    const token = (env.GITHUB_TOKEN || "").trim();
    if (!token) {
      const err = new Error("Missing GITHUB_TOKEN secret in Cloudflare Worker.");
      const alertText = [
        "🚨 **hk-market-scheduler 外部排程觸發失敗**",
        `Cron：\`${controller.cron}\``,
        `錯誤：\`${err.message}\``,
        "請檢查 Cloudflare Worker 的 `GITHUB_TOKEN` 設定。",
      ].join("\n");
      await notifyDiscordError(env, alertText);
      throw err;
    }

    console.log(
      JSON.stringify({
        event: "dispatch_start",
        service: "hk-market-scheduler",
        cron: controller.cron,
        at: now.toISOString(),
        targets: targets.map((t) => `${t.owner}/${t.repo}/${t.workflow}`),
      })
    );

    const results = await Promise.allSettled(
      targets.map(async (target) => {
        await dispatchGitHubWorkflow(token, target);
        console.log(
          JSON.stringify({
            event: "dispatch_success",
            label: target.label,
            repo: `${target.owner}/${target.repo}`,
            workflow: target.workflow,
          })
        );
        return target;
      })
    );

    const failures = [];
    results.forEach((res, idx) => {
      if (res.status === "rejected") {
        const target = targets[idx];
        const reason = res.reason instanceof Error ? res.reason.message : String(res.reason);
        console.error(
          JSON.stringify({
            event: "dispatch_failure",
            label: target.label,
            repo: `${target.owner}/${target.repo}`,
            workflow: target.workflow,
            error: reason,
          })
        );
        failures.push(`- **${target.label}** (\`${target.owner}/${target.repo}\` / \`${target.workflow}\`): \`${reason}\``);
      }
    });

    if (failures.length > 0) {
      const alertText = [
        "🚨 **hk-market-scheduler 外部排程觸發失敗**",
        `Cron：\`${controller.cron}\``,
        ...failures,
        "請檢查 Cloudflare Worker 的 `GITHUB_TOKEN` 是否已授權上述 Repo 的 `Actions: Read and write` 權限。",
      ].join("\n");
      await notifyDiscordError(env, alertText);
      throw new Error(`Failed to dispatch ${failures.length}/${targets.length} workflow(s).`);
    }
  },
};
