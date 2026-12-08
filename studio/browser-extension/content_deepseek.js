// Content Script for DeepSeek Web (https://chat.deepseek.com/*)
// 非 CLI 全自动搬运通道；遇到登录页或人机验证（Turnstile/CAPTCHA）时立即暂停交由用户手动完成。

let dsSelectors = null;

async function getDsSelectors() {
  if (dsSelectors) return dsSelectors;
  try {
    const url = chrome.runtime.getURL("selectors.json");
    const res = await fetch(url);
    const data = await res.json();
    dsSelectors = data.deepseek_web;
  } catch (_e) {
    dsSelectors = {
      input: ["textarea#chat-input", "textarea"],
      sendButton: ["button[aria-label*='Send']:not([disabled])", "button[aria-label*='发送']:not([disabled])"],
      stopButton: ["button[aria-label*='Stop']", "button[aria-label*='停止']"],
      responseContainer: [".ds-markdown", ".ds-markdown--block", "[class*='markdown']"],
      thinkingContainer: ["[class*='think']", "[class*='reasoning']"],
    };
  }
  return dsSelectors;
}

function dsQueryFirst(list) {
  for (const sel of list || []) {
    const el = document.querySelector(sel);
    if (el) return el;
  }
  return null;
}

function dsQueryAllBest(list) {
  for (const sel of list || []) {
    const els = document.querySelectorAll(sel);
    if (els && els.length > 0) return Array.from(els);
  }
  return [];
}

function detectDeepSeekGate() {
  const url = location.href.toLowerCase();
  if (url.includes("sign_in") || url.includes("login")) {
    return "DeepSeek Web 尚未登录，请先在浏览器完成登录";
  }
  if (document.querySelector("iframe[src*='turnstile'], iframe[src*='captcha'], [class*='captcha']")) {
    return "检测到人机验证，请先在浏览器手动完成后点击 Studio 的「继续」";
  }
  return "";
}

function maybeToggleDeepThink(modelHint) {
  const wantR1 = /r1|reason|深度思考/i.test(modelHint || "");
  const candidates = Array.from(document.querySelectorAll("div[role='button'], button"));
  const btn = candidates.find((el) => /深度思考|DeepThink/i.test(el.innerText || el.textContent || ""));
  if (!btn) return;
  const cls = `${btn.className || ""} ${btn.getAttribute("aria-pressed") || ""}`.toLowerCase();
  const isActive = cls.includes("active") || cls.includes("selected") || cls.includes("true") || cls.includes("checked");
  if (wantR1 !== isActive) {
    btn.click();
  }
}

function setReactTextareaValue(el, text) {
  el.focus();
  const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value")?.set;
  if (setter) setter.call(el, text);
  else el.value = text;
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
}

async function waitDeepSeekSettled(sels, prevCount, maxWaitMs = 240000) {
  const start = Date.now();
  let lastText = "";
  let stableSince = 0;

  while (Date.now() - start < maxWaitMs) {
    await new Promise((r) => setTimeout(r, 650));
    const gate = detectDeepSeekGate();
    if (gate) return { needsHumanVerify: true, reason: gate };

    const responses = dsQueryAllBest(sels.responseContainer);
    const stopBtn = dsQueryFirst(sels.stopButton);
    if (responses.length > prevCount) {
      const latest = responses[responses.length - 1];
      const curText = (latest.innerText || latest.textContent || "").trim();
      if (curText && curText === lastText && !stopBtn) {
        if (!stableSince) stableSince = Date.now();
        if (Date.now() - stableSince >= 2000) {
          const thoughts = dsQueryAllBest(sels.thinkingContainer);
          const latestThought = thoughts.length ? (thoughts[thoughts.length - 1].innerText || "").trim() : "";
          return { ok: true, content: curText, thinking: latestThought };
        }
      } else {
        lastText = curText;
        stableSince = 0;
      }
    }
  }
  if (lastText) return { ok: true, content: lastText, thinking: "" };
  return { ok: false, error: "等待 DeepSeek Web 回复超时，请确认页面状态正常" };
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg) return false;

  if (msg.type === "ACP_INSPECT") {
    getDsSelectors().then((sels) => {
      const gate = detectDeepSeekGate();
      const inputEl = dsQueryFirst(sels.input);
      sendResponse({
        loggedIn: !gate && !!inputEl,
        gateReason: gate,
        activeModel: "DeepSeek Web",
        detectedModels: ["DeepSeek-V3（默认）", "DeepSeek-R1（深度思考）"],
      });
    });
    return true;
  }

  if (msg.type === "ACP_EXECUTE_PROMPT") {
    (async () => {
      const sels = await getDsSelectors();
      const gate = detectDeepSeekGate();
      if (gate) {
        sendResponse({ ok: false, needsHumanVerify: true, reason: gate });
        return;
      }
      const inputEl = dsQueryFirst(sels.input);
      if (!inputEl) {
        sendResponse({ ok: false, needsHumanVerify: true, reason: "未找到 DeepSeek 输入框，请确认已登录并打开对话页" });
        return;
      }

      maybeToggleDeepThink(msg.model || "");
      await new Promise((r) => setTimeout(r, 200));

      const prevCount = dsQueryAllBest(sels.responseContainer).length;
      setReactTextareaValue(inputEl, msg.prompt || "");
      await new Promise((r) => setTimeout(r, 300));

      inputEl.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
      const sendBtn = dsQueryFirst(sels.sendButton);
      if (sendBtn && (inputEl.value || "").trim()) {
        sendBtn.click();
      }

      const result = await waitDeepSeekSettled(sels, prevCount);
      result.modelUsed = msg.model || "DeepSeek Web";
      sendResponse(result);
    })();
    return true;
  }

  return false;
});
