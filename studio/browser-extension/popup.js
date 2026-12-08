const DEFAULT_CFG = {
  studioUrl: "http://127.0.0.1:8770",
  bridgeToken: "",
  enableGemini: true,
  enableDeepSeek: true,
  autoOpenTab: false,
};

function renderStatus(st) {
  const pill = document.getElementById("connPill");
  const gw = document.getElementById("gwState");
  const dw = document.getElementById("dwState");
  const err = document.getElementById("errText");

  if (!st) {
    pill.textContent = "未响应";
    pill.className = "pill bad";
    return;
  }
  if (st.connected) {
    pill.textContent = `已连接 (${st.browser || "Browser"})`;
    pill.className = "pill ok";
    err.textContent = "";
  } else {
    pill.textContent = "未连接";
    pill.className = "pill bad";
    err.textContent = st.error || "请确认 Studio 正在运行且 Token 正确";
  }

  const gt = st.tabs && st.tabs.gemini_web;
  const dt = st.tabs && st.tabs.deepseek_web;
  gw.textContent = gt ? (gt.found ? gt.note : "未打开 gemini.google.com") : "已关闭";
  dw.textContent = dt ? (dt.found ? dt.note : "未打开 chat.deepseek.com") : "已关闭";
}

async function load() {
  const cfg = { ...DEFAULT_CFG, ...(await chrome.storage.local.get(DEFAULT_CFG)) };
  document.getElementById("studioUrl").value = cfg.studioUrl;
  document.getElementById("bridgeToken").value = cfg.bridgeToken;
  document.getElementById("enableGemini").checked = !!cfg.enableGemini;
  document.getElementById("enableDeepSeek").checked = !!cfg.enableDeepSeek;
  document.getElementById("autoOpenTab").checked = !!cfg.autoOpenTab;

  chrome.runtime.sendMessage({ type: "ACP_POPUP_STATUS" }, (st) => renderStatus(st));
}

document.getElementById("saveBtn").addEventListener("click", async () => {
  const next = {
    studioUrl: document.getElementById("studioUrl").value.trim() || DEFAULT_CFG.studioUrl,
    bridgeToken: document.getElementById("bridgeToken").value.trim(),
    enableGemini: document.getElementById("enableGemini").checked,
    enableDeepSeek: document.getElementById("enableDeepSeek").checked,
    autoOpenTab: document.getElementById("autoOpenTab").checked,
  };
  await chrome.storage.local.set(next);
  chrome.runtime.sendMessage({ type: "ACP_CONFIG_SAVED" }, (st) => renderStatus(st));
});

document.getElementById("syncBtn").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "ACP_POPUP_STATUS" }, (st) => renderStatus(st));
});

load();
