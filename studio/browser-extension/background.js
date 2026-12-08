// Multi-Agent Studio v5.5 Browser Bridge Service Worker (Chrome & Edge MV3)

const DEFAULT_CFG = {
  studioUrl: "http://127.0.0.1:8770",
  bridgeToken: "",
  enableGemini: true,
  enableDeepSeek: true,
  autoOpenTab: false,
};

const TARGETS = {
  gemini_web: {
    urlPattern: "https://gemini.google.com/*",
    defaultUrl: "https://gemini.google.com/app",
    cfgKey: "enableGemini",
  },
  deepseek_web: {
    urlPattern: "https://chat.deepseek.com/*",
    defaultUrl: "https://chat.deepseek.com/",
    cfgKey: "enableDeepSeek",
  },
};

let pollingLoops = { gemini_web: false, deepseek_web: false };
let lastStatus = {
  connected: false,
  error: "",
  browser: detectBrowserName(),
  tabs: { gemini_web: null, deepseek_web: null },
  updatedAt: 0,
};

function detectBrowserName() {
  const ua = (self.navigator && self.navigator.userAgent) || "";
  if (ua.includes("Edg/")) return "Microsoft Edge";
  if (ua.includes("Chrome/")) return "Google Chrome";
  return "Chromium";
}

async function getConfig() {
  const stored = await chrome.storage.local.get(DEFAULT_CFG);
  return { ...DEFAULT_CFG, ...stored };
}

async function studioFetch(cfg, path, options = {}) {
  const base = (cfg.studioUrl || DEFAULT_CFG.studioUrl).replace(/\/+$/, "");
  const headers = {
    "Content-Type": "application/json",
    "X-Studio-Bridge-Token": (cfg.bridgeToken || "").trim(),
    ...(options.headers || {}),
  };
  const resp = await fetch(base + path, { ...options, headers });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || `HTTP ${resp.status}`);
  }
  return data;
}

async function findTargetTab(agentId, autoOpen = false) {
  const meta = TARGETS[agentId];
  if (!meta) return null;
  const tabs = await chrome.tabs.query({ url: meta.urlPattern });
  if (tabs && tabs.length > 0) {
    const active = tabs.find((t) => t.active) || tabs[0];
    return active;
  }
  if (autoOpen) {
    return await chrome.tabs.create({ url: meta.defaultUrl, active: false });
  }
  return null;
}

async function inspectTab(tabId) {
  try {
    const res = await chrome.tabs.sendMessage(tabId, { type: "ACP_INSPECT" });
    return res || null;
  } catch (_err) {
    return null;
  }
}

async function sendHeartbeats() {
  const cfg = await getConfig();
  if (!(cfg.bridgeToken || "").trim()) {
    lastStatus = { ...lastStatus, connected: false, error: "尚未填写 Studio Bridge Token", updatedAt: Date.now() };
    chrome.action.setBadgeText({ text: "KEY" });
    chrome.action.setBadgeBackgroundColor({ color: "#b45309" });
    return lastStatus;
  }

  const agentsPayload = [];
  const tabSummary = { gemini_web: null, deepseek_web: null };

  for (const agentId of Object.keys(TARGETS)) {
    const meta = TARGETS[agentId];
    if (!cfg[meta.cfgKey]) continue;
    const tab = await findTargetTab(agentId, false);
    if (!tab) {
      tabSummary[agentId] = { found: false, note: "未打开对应网页标签" };
      continue;
    }
    const info = await inspectTab(tab.id);
    const activeModel = (info && info.activeModel) || "";
    const detectedModels = (info && Array.isArray(info.detectedModels)) ? info.detectedModels : [];
    const loggedIn = info ? info.loggedIn !== false : true;
    const note = loggedIn
      ? `标签页就绪${activeModel ? " · " + activeModel : ""}`
      : "标签页未登录或需验证";
    tabSummary[agentId] = { found: true, tabId: tab.id, url: tab.url, activeModel, loggedIn, note };
    agentsPayload.push({
      agent_id: agentId,
      client_id: `${detectBrowserName().toLowerCase().replace(/\s+/g, "-")}-${agentId}`,
      client_kind: "browser-extension",
      browser: detectBrowserName(),
      page_url: tab.url || "",
      tab_ready: loggedIn,
      active_model: activeModel,
      detected_models: detectedModels,
      status_note: note,
    });
  }

  try {
    await studioFetch(cfg, "/api/bridge/heartbeat", {
      method: "POST",
      body: JSON.stringify({ agents: agentsPayload }),
    });
    lastStatus = {
      connected: true,
      error: "",
      browser: detectBrowserName(),
      tabs: tabSummary,
      updatedAt: Date.now(),
    };
    chrome.action.setBadgeText({ text: agentsPayload.length ? "ON" : "IDLE" });
    chrome.action.setBadgeBackgroundColor({ color: agentsPayload.length ? "#166534" : "#52525b" });
  } catch (err) {
    lastStatus = {
      connected: false,
      error: String(err.message || err),
      browser: detectBrowserName(),
      tabs: tabSummary,
      updatedAt: Date.now(),
    };
    chrome.action.setBadgeText({ text: "OFF" });
    chrome.action.setBadgeBackgroundColor({ color: "#b91c1c" });
  }
  return lastStatus;
}

async function waitForUserResume(cfg, taskId, maxWaitMs = 600000) {
  const start = Date.now();
  while (Date.now() - start < maxWaitMs) {
    await new Promise((r) => setTimeout(r, 1500));
    try {
      const st = await studioFetch(cfg, `/api/bridge/task-state?task_id=${encodeURIComponent(taskId)}`, { method: "GET" });
      if (!st.task) return false;
      if (st.task.state === "cancelled" || st.task.state === "failed" || st.task.state === "completed") {
        return false;
      }
      if (st.task.resume_requested || st.task.state === "streaming") {
        return true;
      }
    } catch (_err) {
      // ignore transient poll hiccup
    }
  }
  return false;
}

async function executeTaskOnTab(cfg, agentId, task) {
  chrome.action.setBadgeText({ text: "RUN" });
  chrome.action.setBadgeBackgroundColor({ color: "#1d4ed8" });

  try {
    const tab = await findTargetTab(agentId, !!cfg.autoOpenTab);
    if (!tab) {
      await studioFetch(cfg, "/api/bridge/submit", {
        method: "POST",
        body: JSON.stringify({
          task_id: task.task_id,
          error: `浏览器中未找到已打开的 ${agentId === "gemini_web" ? "gemini.google.com" : "chat.deepseek.com"} 标签页`,
        }),
      });
      return;
    }

    const fullPrompt = task.system_prompt
      ? `[系统角色与要求]\n${task.system_prompt}\n\n[本次任务内容]\n${task.prompt}`
      : task.prompt;

    await studioFetch(cfg, "/api/bridge/progress", {
      method: "POST",
      body: JSON.stringify({
        task_id: task.task_id,
        status: `已投递到 ${detectBrowserName()} 标签页，正在发送 Prompt…`,
      }),
    });

    const runOnce = async () => {
      return await chrome.tabs.sendMessage(tab.id, {
        type: "ACP_EXECUTE_PROMPT",
        taskId: task.task_id,
        model: task.model || "",
        prompt: fullPrompt,
      });
    };

    let result = await runOnce();

    // 若遇到登录墙或人机验证：严禁绕过，暂停并等待用户手动处理后点「继续」
    if (result && result.needsHumanVerify) {
      chrome.action.setBadgeText({ text: "!" });
      chrome.action.setBadgeBackgroundColor({ color: "#b45309" });
      await studioFetch(cfg, "/api/bridge/progress", {
        method: "POST",
        body: JSON.stringify({
          task_id: task.task_id,
          pause_reason: result.reason || "目标网页需要登录或人机验证，请在浏览器手动完成后点击 Studio 的「继续」按钮",
        }),
      });
      const resumed = await waitForUserResume(cfg, task.task_id);
      if (!resumed) return;
      result = await runOnce();
    }

    if (!result || !result.ok) {
      await studioFetch(cfg, "/api/bridge/submit", {
        method: "POST",
        body: JSON.stringify({
          task_id: task.task_id,
          error: (result && result.error) || "网页脚本未能提取到回复，请检查是否已登录或刷新目标页面",
        }),
      });
      return;
    }

    await studioFetch(cfg, "/api/bridge/submit", {
      method: "POST",
      body: JSON.stringify({
        task_id: task.task_id,
        content: result.content || "",
        thinking: result.thinking || "",
        model_used: result.modelUsed || task.model || "",
      }),
    });
  } catch (err) {
    try {
      await studioFetch(cfg, "/api/bridge/submit", {
        method: "POST",
        body: JSON.stringify({
          task_id: task.task_id,
          error: `浏览器扩展执行异常：${String(err.message || err)}`,
        }),
      });
    } catch (_e) {}
  } finally {
    sendHeartbeats().catch(() => {});
  }
}

async function startPollLoop(agentId) {
  if (pollingLoops[agentId]) return;
  pollingLoops[agentId] = true;
  try {
    while (true) {
      const cfg = await getConfig();
      const meta = TARGETS[agentId];
      if (!cfg[meta.cfgKey] || !(cfg.bridgeToken || "").trim()) {
        await new Promise((r) => setTimeout(r, 4000));
        continue;
      }
      const tab = await findTargetTab(agentId, false);
      if (!tab) {
        await new Promise((r) => setTimeout(r, 4000));
        continue;
      }
      try {
        const qs = new URLSearchParams({
          agent: agentId,
          timeout: "10",
          client_id: `${detectBrowserName().toLowerCase().replace(/\s+/g, "-")}-${agentId}`,
          kind: "browser-extension",
          browser: detectBrowserName(),
          page_url: tab.url || "",
          note: "标签页监听中",
        });
        const res = await studioFetch(cfg, `/api/bridge/poll?${qs.toString()}`, { method: "GET" });
        if (res && res.task) {
          await executeTaskOnTab(cfg, agentId, res.task);
        }
      } catch (_err) {
        await new Promise((r) => setTimeout(r, 4000));
      }
    }
  } finally {
    pollingLoops[agentId] = false;
  }
}

function ensureRunning() {
  sendHeartbeats().catch(() => {});
  startPollLoop("gemini_web");
  startPollLoop("deepseek_web");
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create("acp-studio-keepalive", { periodInMinutes: 0.4 });
  ensureRunning();
});

chrome.runtime.onStartup.addListener(() => {
  chrome.alarms.create("acp-studio-keepalive", { periodInMinutes: 0.4 });
  ensureRunning();
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "acp-studio-keepalive") {
    ensureRunning();
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === "ACP_POPUP_STATUS") {
    sendHeartbeats().then((st) => sendResponse(st));
    return true;
  }
  if (msg && msg.type === "ACP_CONFIG_SAVED") {
    ensureRunning();
    sendHeartbeats().then((st) => sendResponse(st));
    return true;
  }
  return false;
});

ensureRunning();
