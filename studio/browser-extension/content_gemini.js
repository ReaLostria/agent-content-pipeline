// Content Script for Gemini Web (https://gemini.google.com/*)
// 仅在用户主动加载扩展并登录自己的账号后运行；遇到登录墙或人机验证时立即暂停交由用户手动处理。

let cachedSelectors = null;

async function getSelectors() {
  if (cachedSelectors) return cachedSelectors;
  try {
    const url = chrome.runtime.getURL("selectors.json");
    const res = await fetch(url);
    const data = await res.json();
    cachedSelectors = data.gemini_web;
  } catch (_e) {
    cachedSelectors = {
      input: ["rich-textarea div.ql-editor[contenteditable='true']", "div[contenteditable='true'][role='textbox']"],
      sendButton: ["button.send-button:not([disabled])", "button[aria-label*='Send']:not([disabled])", "button[aria-label*='发送']:not([disabled])"],
      stopButton: ["button[aria-label*='Stop']", "button[aria-label*='停止']"],
      responseContainer: ["model-response message-content", "model-response .markdown", ".model-response-text"],
      thinkingContainer: ["model-thoughts", ".thoughts-content"],
      modelLabel: ["[data-test-id='bard-mode-menu-button']", "button.logo-pill-btn"],
    };
  }
  return cachedSelectors;
}

function queryFirst(list) {
  for (const sel of list || []) {
    const el = document.querySelector(sel);
    if (el) return el;
  }
  return null;
}

function queryAllBest(list) {
  for (const sel of list || []) {
    const els = document.querySelectorAll(sel);
    if (els && els.length > 0) return Array.from(els);
  }
  return [];
}

function detectHumanGate() {
  const url = location.href.toLowerCase();
  if (url.includes("accounts.google.com") || url.includes("signin")) {
    return "Gemini Web 尚未登录，请先在浏览器完成 Google 登录";
  }
  if (document.querySelector("iframe[src*='recaptcha'], iframe[src*='captcha'], #captcha-form")) {
    return "检测到人机验证（CAPTCHA），请先在浏览器手动完成验证";
  }
  return "";
}

function detectActiveModel(sels) {
  const el = queryFirst(sels.modelLabel);
  if (!el) return "";
  return (el.innerText || el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 60);
}

function setPromptText(inputEl, text) {
  inputEl.focus();
  if (inputEl.tagName === "TEXTAREA" || inputEl.tagName === "INPUT") {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value")?.set;
    if (setter) setter.call(inputEl, text);
    else inputEl.value = text;
    inputEl.dispatchEvent(new Event("input", { bubbles: true }));
    return;
  }
  // contenteditable / Quill editor
  inputEl.innerHTML = "";
  const lines = String(text || "").split("\n");
  for (const ln of lines) {
    const p = document.createElement("p");
    p.textContent = ln || "\u200B";
    inputEl.appendChild(p);
  }
  inputEl.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
}

async function waitUntilSettled(sels, prevCount, maxWaitMs = 240000) {
  const start = Date.now();
  let lastText = "";
  let stableSince = 0;

  while (Date.now() - start < maxWaitMs) {
    await new Promise((r) => setTimeout(r, 600));
    const gate = detectHumanGate();
    if (gate) return { needsHumanVerify: true, reason: gate };

    const responses = queryAllBest(sels.responseContainer);
    const stopBtn = queryFirst(sels.stopButton);
    if (responses.length > prevCount) {
      const latest = responses[responses.length - 1];
      const curText = (latest.innerText || latest.textContent || "").trim();
      if (curText && curText === lastText && !stopBtn) {
        if (!stableSince) stableSince = Date.now();
        if (Date.now() - stableSince >= 1800) {
          const thoughts = queryAllBest(sels.thinkingContainer);
          const latestThought = thoughts.length ? (thoughts[thoughts.length - 1].innerText || "").trim() : "";
          return { ok: true, content: curText, thinking: latestThought };
        }
      } else {
        lastText = curText;
        stableSince = 0;
      }
    }
  }
  if (lastText) {
    return { ok: true, content: lastText, thinking: "" };
  }
  return { ok: false, error: "等待 Gemini Web 生成回复超时，请确认页面未卡住" };
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg) return false;

  if (msg.type === "ACP_INSPECT") {
    getSelectors().then((sels) => {
      const gate = detectHumanGate();
      const inputEl = queryFirst(sels.input);
      const activeModel = detectActiveModel(sels);
      sendResponse({
        loggedIn: !gate && !!inputEl,
        gateReason: gate,
        activeModel,
        detectedModels: activeModel ? [activeModel] : [],
      });
    });
    return true;
  }

  if (msg.type === "ACP_EXECUTE_PROMPT") {
    (async () => {
      const sels = await getSelectors();
      const gate = detectHumanGate();
      if (gate) {
        sendResponse({ ok: false, needsHumanVerify: true, reason: gate });
        return;
      }
      const inputEl = queryFirst(sels.input);
      if (!inputEl) {
        sendResponse({ ok: false, needsHumanVerify: true, reason: "未找到 Gemini 输入框，请确认已登录并处于对话页面" });
        return;
      }

      const prevCount = queryAllBest(sels.responseContainer).length;
      setPromptText(inputEl, msg.prompt || "");
      await new Promise((r) => setTimeout(r, 350));

      const sendBtn = queryFirst(sels.sendButton);
      if (sendBtn) {
        sendBtn.click();
      } else {
        inputEl.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, bubbles: true }));
      }

      const result = await waitUntilSettled(sels, prevCount);
      result.modelUsed = detectActiveModel(sels) || msg.model || "Gemini Web";
      sendResponse(result);
    })();
    return true;
  }

  return false;
});
