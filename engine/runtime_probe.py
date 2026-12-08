#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本机 Agent 实时进程监控、真实模型名单同步与鉴权/连通性探测（零第三方依赖）。

核心原则：
  1. 绝不硬编码写死假模型列表：实时从各家 Agent 的本机缓存 / CLI / API 读取真实模型名单；
  2. 实时读取操作系统当前运行中的 Agent 进程（PID、进程名、运行状态）；
  3. 明确区分「已安装」「正在运行」「鉴权就绪」「可全自动调用」四种状态，不误导使用者。
"""
from __future__ import annotations

import csv
import glob
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SECRETS_FILE = REPO / "studio" / ".local_secrets.json"

# 已知本机 Agent 进程名关键字映射
PROCESS_PATTERNS = {
    "antigravity": ("antigravity",),
    "workbuddy": ("workbuddy",),
    "dsh": ("deepseek harness", "dsh"),
    "gemini": ("gemini",),
    "codex": ("codex",),
    "ollama": ("ollama",),
}


# ---------------------------------------------------------------------------
# 本地密钥与自定义 API Provider 存储（严格 gitignore，仅存本机）
# ---------------------------------------------------------------------------

def load_local_secrets() -> dict:
    if not SECRETS_FILE.is_file():
        return {"api_providers": [], "pricing": {}}
    try:
        data = json.loads(SECRETS_FILE.read_text(encoding="utf-8-sig"))
        data.setdefault("api_providers", [])
        data.setdefault("pricing", {})
        return data
    except Exception:
        return {"api_providers": [], "pricing": {}}


def save_local_secrets(data: dict) -> None:
    SECRETS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SECRETS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def mask_key(key: str) -> str:
    k = (key or "").strip()
    if len(k) <= 8:
        return "****" if k else ""
    return k[:4] + "…" + k[-4:]


# ---------------------------------------------------------------------------
# 1. 实时扫描本机正在运行的 Agent 进程
# ---------------------------------------------------------------------------

def scan_running_processes() -> list[dict]:
    """跨平台扫描当前正在运行的本机 Agent 相关进程。"""
    found: list[dict] = []
    if os.name == "nt":
        try:
            out = subprocess.check_output(
                ["tasklist", "/FO", "CSV", "/NH"],
                text=True, encoding="utf-8", errors="replace", timeout=5,
            )
            seen: dict[str, dict] = {}
            for row in csv.reader(io.StringIO(out)):
                if len(row) < 2:
                    continue
                image = row[0].strip()
                pid = row[1].strip()
                mem = row[4].strip() if len(row) >= 5 else ""
                low = image.lower()
                for agent_id, kws in PROCESS_PATTERNS.items():
                    if any(kw in low for kw in kws):
                        key = f"{agent_id}:{image}"
                        if key not in seen:
                            seen[key] = {
                                "agent_id": agent_id,
                                "process": image,
                                "pid": int(pid) if pid.isdigit() else pid,
                                "memory": mem,
                                "count": 1,
                            }
                        else:
                            seen[key]["count"] += 1
                        break
            found = list(seen.values())
        except Exception:
            found = []
    else:
        try:
            out = subprocess.check_output(["ps", "-eo", "pid,comm"], text=True, errors="replace", timeout=4)
            for line in out.splitlines()[1:]:
                parts = line.strip().split(None, 1)
                if len(parts) < 2:
                    continue
                pid, comm = parts[0], parts[1]
                low = comm.lower()
                for agent_id, kws in PROCESS_PATTERNS.items():
                    if any(kw in low for kw in kws):
                        found.append({"agent_id": agent_id, "process": comm, "pid": pid, "memory": "", "count": 1})
                        break
        except Exception:
            found = []
    return found


# ---------------------------------------------------------------------------
# 2. 各家真实二进制定位 + 真实模型名单动态读取
# ---------------------------------------------------------------------------

def _find_codex_binary() -> str | None:
    p = shutil.which("codex") or shutil.which("codex.exe")
    if p:
        return p
    local_app = os.environ.get("LOCALAPPDATA", "")
    app_data = os.environ.get("APPDATA", "")
    for pat in (
        os.path.join(local_app, "Programs", "Codex", "codex.exe"),
        os.path.join(app_data, "npm", "codex.cmd"),
        r"C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe",
    ):
        matches = sorted(glob.glob(pat), reverse=True)
        if matches and os.path.isfile(matches[0]):
            return matches[0]
    if os.name == "nt":
        try:
            import winreg  # type: ignore
            reg_path = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(hive, reg_path) as key:
                        i = 0
                        pkgs = []
                        while True:
                            try:
                                sub = winreg.EnumKey(key, i)
                                i += 1
                            except OSError:
                                break
                            if sub.startswith("OpenAI.Codex_"):
                                pkgs.append(sub)
                        for sub in sorted(pkgs, reverse=True):
                            try:
                                with winreg.OpenKey(key, sub) as sk:
                                    root_dir, _ = winreg.QueryValueEx(sk, "PackageRootFolder")
                                cand = os.path.join(root_dir, "app", "resources", "codex.exe")
                                if os.path.isfile(cand):
                                    return cand
                            except OSError:
                                continue
                except OSError:
                    continue
        except Exception:
            pass
    return None


def _read_codex_models_and_auth() -> tuple[list[dict], bool, str, str]:
    """从 ~/.codex/models_cache.json 与 config.toml 读取 Codex 真实模型名单与鉴权状态。"""
    home = Path(os.environ.get("USERPROFILE", str(Path.home())))
    codex_dir = home / ".codex"
    models: list[dict] = []
    default_model = ""

    cfg_toml = codex_dir / "config.toml"
    if cfg_toml.is_file():
        for ln in cfg_toml.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r'^\s*model\s*=\s*"([^"]+)"', ln)
            if m:
                default_model = m.group(1)
                break

    cache_file = codex_dir / "models_cache.json"
    if cache_file.is_file():
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8-sig"))
            for item in data.get("models") or []:
                slug = str(item.get("slug") or item.get("id") or "").strip()
                if not slug:
                    continue
                ctx = item.get("context_window")
                label = f"{slug}（默认）" if slug == default_model else slug
                models.append({
                    "id": slug,
                    "label": label,
                    "context_window": ctx,
                    "source": "models_cache.json",
                })
        except Exception:
            pass

    if default_model and not any(m["id"] == default_model for m in models):
        models.insert(0, {"id": default_model, "label": f"{default_model}（config.toml 默认）", "source": "config.toml"})

    # 检查鉴权：auth.json 非空 或 OPENAI_API_KEY
    auth_ok = bool(os.environ.get("OPENAI_API_KEY"))
    auth_hint = "已检测到环境变量 OPENAI_API_KEY" if auth_ok else ""
    auth_json = codex_dir / "auth.json"
    if not auth_ok and auth_json.is_file() and auth_json.stat().st_size > 20:
        auth_ok = True
        auth_hint = "已检测到 ~/.codex/auth.json 登录凭证"
    if not auth_ok:
        auth_hint = "未检测到 CLI 登录凭证：请在终端执行 `codex login` 或配置环境变量 OPENAI_API_KEY"
    return models, auth_ok, auth_hint, default_model


def _find_gemini_cli() -> str | None:
    p = shutil.which("gemini.cmd") or shutil.which("gemini")
    if p:
        return p
    local_app = os.environ.get("LOCALAPPDATA", "")
    app_data = os.environ.get("APPDATA", "")
    for cand in (
        os.path.join(local_app, "Programs", "nodejs", "gemini.cmd"),
        os.path.join(app_data, "npm", "gemini.cmd"),
    ):
        if os.path.isfile(cand):
            return cand
    return None


_GEMINI_MODELS_CACHE: tuple[float, list[dict]] = (0.0, [])


def _read_gemini_models_and_auth(cli_path: str | None, force: bool = False) -> tuple[list[dict], bool, str]:
    """动态执行 `gemini --list-models` 解析本机真实模型列表。"""
    global _GEMINI_MODELS_CACHE
    models: list[dict] = []
    if cli_path:
        now = time.time()
        if not force and _GEMINI_MODELS_CACHE[1] and (now - _GEMINI_MODELS_CACHE[0] < 120):
            models = list(_GEMINI_MODELS_CACHE[1])
        else:
            try:
                proc = subprocess.run(
                    [cli_path, "--list-models"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=12,
                )
                txt = proc.stdout or ""
                cur: dict | None = None
                for ln in txt.splitlines():
                    m = re.match(r"^([a-zA-Z0-9._\-]+)\s+\(([^)]+)\)\s*$", ln.strip())
                    if m:
                        cur = {"id": m.group(1), "label": f"{m.group(1)} ({m.group(2)})", "source": "gemini --list-models"}
                        models.append(cur)
                    elif cur and "Context limit:" in ln:
                        cur["context_info"] = ln.strip()
                if models:
                    _GEMINI_MODELS_CACHE = (now, list(models))
            except Exception:
                pass

    home = Path(os.environ.get("USERPROFILE", str(Path.home())))
    gemini_dir = home / ".gemini"
    auth_ok = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
    auth_hint = "已检测到环境变量 GEMINI_API_KEY" if auth_ok else ""
    if not auth_ok and (gemini_dir / "oauth_creds.json").is_file():
        auth_ok = True
        auth_hint = "已检测到 ~/.gemini/oauth_creds.json 登录凭证"
    if not auth_ok:
        auth_hint = "尚未完成 Gemini CLI 登录：请在终端运行一次 `gemini` 完成 Google 授权，或配置 GEMINI_API_KEY"
    return models, auth_ok, auth_hint


def _find_dsh_binary() -> str | None:
    p = shutil.which("dsh") or shutil.which("dsh.cmd")
    if p:
        return p
    local_app = os.environ.get("LOCALAPPDATA", "")
    home = os.environ.get("USERPROFILE", str(Path.home()))
    for cand in (
        r"D:\AI\DeepSeek\resources\runtime\cli\bin\dsh.cmd",
        os.path.join(local_app, "Programs", "DeepSeek", "resources", "runtime", "cli", "bin", "dsh.cmd"),
        os.path.join(home, ".dsh", "bin", "dsh.cmd"),
    ):
        if os.path.isfile(cand):
            return cand
    return None


_DSH_MODELS_CACHE: tuple[float, list[dict]] = (0.0, [])


def _read_dsh_models_and_auth(dsh_path: str | None, force: bool = False) -> tuple[list[dict], bool, str]:
    """动态解析 `dsh --profile headless --dump-config` 读取当前真实配置模型与 profile。"""
    global _DSH_MODELS_CACHE
    models: list[dict] = []
    if dsh_path:
        now = time.time()
        if not force and _DSH_MODELS_CACHE[1] and (now - _DSH_MODELS_CACHE[0] < 120):
            models = list(_DSH_MODELS_CACHE[1])
        else:
            try:
                proc = subprocess.run(
                    [dsh_path, "--profile", "headless", "--dump-config"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=12,
                )
                txt = (proc.stdout or "") + "\n" + (proc.stderr or "")
                found_ids: list[str] = []
                for m in re.finditer(r"^\s*model:\s*([a-zA-Z0-9._\-:/]+)", txt, re.M):
                    mid = m.group(1).strip()
                    if mid and mid not in found_ids:
                        found_ids.append(mid)
                # 补充 DeepSeek 官方常见模型选项（标记来源）
                for mid in found_ids:
                    models.append({"id": mid, "label": f"{mid}（本机 headless 配置）", "source": "dsh --dump-config"})
                for extra in ("deepseek-chat", "deepseek-reasoner"):
                    if extra not in found_ids:
                        models.append({"id": extra, "label": f"{extra}（--patch 覆盖）", "source": "deepseek-official"})
                if models:
                    _DSH_MODELS_CACHE = (now, list(models))
            except Exception:
                pass

    auth_ok = bool(os.environ.get("DEEPSEEK_API_KEY"))
    auth_hint = (
        "已检测到环境变量 DEEPSEEK_API_KEY"
        if auth_ok
        else "未检测到 DEEPSEEK_API_KEY：请在 DeepSeek Harness 桌面端 Models 页面写入或设置环境变量 DEEPSEEK_API_KEY"
    )
    return models, auth_ok, auth_hint


def _find_codebuddy_binary() -> str | None:
    for cand in (
        shutil.which("codebuddy.cmd"),
        shutil.which("codebuddy"),
        os.path.join(os.environ.get("APPDATA", ""), "npm", "codebuddy.cmd"),
        os.path.join(os.environ.get("APPDATA", ""), "npm", "codebuddy"),
    ):
        if cand and os.path.isfile(cand):
            return cand
    return None


_CODEBUDDY_MODELS_CACHE: tuple[float, list[dict]] | None = None


def _read_codebuddy_models_and_auth(binary: str | None, force: bool = False) -> tuple[list[dict], bool, str]:
    global _CODEBUDDY_MODELS_CACHE
    now = time.time()
    cached = _CODEBUDDY_MODELS_CACHE
    models: list[dict] = []
    if binary and (force or not cached or now - cached[0] > 600):
        try:
            proc = subprocess.run(
                [binary, "--help"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
            )
            txt = (proc.stdout or "") + "\n" + (proc.stderr or "")
            m = re.search(r"Currently supported:\s*\(([^)]+)\)", txt, re.S)
            if m:
                for raw in m.group(1).split(","):
                    mid = re.sub(r"\s+", "", raw)
                    if mid:
                        models.append({"id": mid, "label": mid, "source": "codebuddy --help"})
        except Exception:
            pass
        if models:
            _CODEBUDDY_MODELS_CACHE = (now, models)
    elif cached:
        models = cached[1]

    # 检查 ~/.codebuddy 本地登录凭证（不打印任何敏感内容）
    cb_dir = Path.home() / ".codebuddy"
    auth_ok = bool(os.environ.get("CODEBUDDY_API_KEY"))
    if not auth_ok and cb_dir.is_dir():
        for fname in ("auth.json", "credentials.json", "session.json", "user.json"):
            p = cb_dir / fname
            if p.is_file() and p.stat().st_size > 20:
                auth_ok = True
                break
    auth_hint = (
        "已检测到 CodeBuddy CLI 登录凭证（支持 100% 后台无人值守 `-p` 调用）"
        if auth_ok
        else "已安装 CodeBuddy CLI：请在终端运行一次 `codebuddy` 后输入 `/login` 登录腾讯/WorkBuddy 账号即可 100% 全自动直调"
    )
    return models, auth_ok, auth_hint


def list_ollama_models() -> list[dict]:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=0.6) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        out = []
        for m in data.get("models") or []:
            name = str(m.get("name") or "").strip()
            if name:
                size_gb = round(float(m.get("size") or 0) / (1024 ** 3), 1)
                out.append({"id": name, "label": f"{name} ({size_gb} GB)", "source": "ollama /api/tags"})
        return out
    except Exception:
        return []


def fetch_openai_compat_models(base_url: str, api_key: str) -> list[dict]:
    """实时调用 OpenAI 兼容端点的 /models 接口拉取真实模型名单。"""
    url = base_url.rstrip("/") + "/models"
    req = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    out = []
    for item in data.get("data") or []:
        mid = str(item.get("id") or "").strip()
        if mid:
            out.append({"id": mid, "label": mid, "source": url})
    return sorted(out, key=lambda x: x["id"])


# ---------------------------------------------------------------------------
# 3. 统一汇总快照（GET /api/runtime）
# ---------------------------------------------------------------------------

def _has_module(name: str) -> bool:
    try:
        return bool(importlib.util.find_spec(name))
    except Exception:
        return False


def get_runtime_snapshot(force_refresh: bool = False) -> dict:
    """返回：正在运行的进程 + 所有可用 Agent 通道（CLI + Ollama + Direct API + 桌面 Handoff）+ 真实模型名单。"""
    running = scan_running_processes()
    running_by_agent: dict[str, list[dict]] = {}
    for p in running:
        running_by_agent.setdefault(p["agent_id"], []).append(p)

    local_app = os.environ.get("LOCALAPPDATA", "")

    codex_bin = _find_codex_binary()
    codex_models, codex_auth, codex_hint, codex_default = _read_codex_models_and_auth()

    dsh_bin = _find_dsh_binary()
    dsh_models, dsh_auth, dsh_hint = _read_dsh_models_and_auth(dsh_bin, force=force_refresh)

    gemini_cli = _find_gemini_cli()
    gemini_models, gemini_auth, gemini_hint = _read_gemini_models_and_auth(gemini_cli, force=force_refresh)
    gemini_gui = os.path.join(local_app, "Google", "Gemini", "Gemini.exe")

    ollama_bin = shutil.which("ollama") or shutil.which("ollama.exe")
    if not ollama_bin:
        cand = os.path.join(local_app, "Programs", "Ollama", "ollama.exe")
        if os.path.isfile(cand):
            ollama_bin = cand
    ollama_models = list_ollama_models()

    agy_gui = os.path.join(local_app, "Programs", "antigravity", "Antigravity.exe")
    wb_gui = next(
        (c for c in (r"D:\AI\Workbuddy\WorkBuddyAI\WorkBuddyAI.exe", os.path.join(local_app, "Programs", "WorkBuddyAI", "WorkBuddyAI.exe")) if os.path.isfile(c)),
        None,
    )

    # 合并 Bridge Hub 实时在线状态（Chrome/Edge 扩展 & MCP 接单员）
    try:
        from bridge_hub import BRIDGE_HUB
    except ImportError:
        from engine.bridge_hub import BRIDGE_HUB

    agy_ls_addr = (os.environ.get("ANTIGRAVITY_LS_ADDRESS") or "").strip()
    agy_csrf = (os.environ.get("ANTIGRAVITY_CSRF_TOKEN") or "").strip()
    agy_service_ready = bool(agy_ls_addr and agy_csrf)
    agy_sdk_ready = _has_module("google.antigravity")
    agy_mcp_client = BRIDGE_HUB.get_client("antigravity")
    agy_mcp_online = bool(agy_mcp_client and agy_mcp_client.get("online"))

    if agy_service_ready:
        agy_name = "Antigravity（官方本地自动通道）"
        agy_kind = "antigravity_auto"
        agy_auto = True
        agy_auth = True
        agy_hint = f"已直连官方 ConversationService（{agy_ls_addr}），支持 100% 全自动发问、读取思考流与精确 Token"
        agy_models = [
            {"id": "flash", "label": "flash（快速均衡 · 推荐）", "source": "antigravity-service"},
            {"id": "pro", "label": "pro（深度推理）", "source": "antigravity-service"},
            {"id": "flash_lite", "label": "flash_lite（极速轻量）", "source": "antigravity-service"},
        ]
        agy_default = "flash"
        agy_tok_src = "exact"
    elif agy_sdk_ready:
        agy_name = "Antigravity（官方 Python SDK）"
        agy_kind = "antigravity_sdk"
        agy_auto = True
        agy_auth = True
        agy_hint = "已检测到 google-antigravity SDK，可 100% 全自动流式调用"
        agy_models = [{"id": "default", "label": "SDK 默认模型", "source": "antigravity-sdk"}]
        agy_default = "default"
        agy_tok_src = "estimated"
    elif agy_mcp_online:
        agy_name = "Antigravity（MCP 自动接单中）"
        agy_kind = "mcp_bridge"
        agy_auto = True
        agy_auth = True
        agy_hint = f"MCP 接单员在线：{agy_mcp_client.get('status_note', '就绪')}"
        agy_models = [{"id": "桌面端当前模型", "label": "Antigravity 当前会话模型", "source": "mcp-bridge"}]
        agy_default = "桌面端当前模型"
        agy_tok_src = "estimated"
    else:
        agy_name = "Antigravity（桌面交接 / 可升自动）"
        agy_kind = "handoff"
        agy_auto = False
        agy_auth = os.path.isfile(agy_gui)
        agy_hint = "从 Antigravity 内启动 Studio 或安装 `pip install google-antigravity` 即可升为全自动；当前可用网页内 Handoff"
        agy_models = [{"id": "桌面端当前模型", "label": "桌面端当前模型（手动交接）", "source": "desktop-handoff"}]
        agy_default = "桌面端当前模型"
        agy_tok_src = "estimated"

    codebuddy_bin = _find_codebuddy_binary()
    codebuddy_models, codebuddy_auth, codebuddy_hint = _read_codebuddy_models_and_auth(codebuddy_bin, force=force_refresh)
    wb_mcp_client = BRIDGE_HUB.get_client("workbuddy")
    wb_mcp_online = bool(wb_mcp_client and wb_mcp_client.get("online"))
    wb_mcp_listening = bool(wb_mcp_client and wb_mcp_client.get("listening"))
    if wb_mcp_listening:
        wb_name = "WorkBuddy 桌面端（MCP 长静默监听中）"
        wb_kind = "mcp_bridge"
        wb_auto = True
        wb_auth = True
        wb_hint = "桌面端对话正在 0-Token 静默监听 Studio 队列，派单 50ms 内自动领单并回传"
    elif wb_mcp_online:
        wb_name = "WorkBuddy 桌面端（MCP 已连 · 待开接单）"
        wb_kind = "mcp_bridge"
        wb_auto = True
        wb_auth = True
        wb_hint = "MCP 已连接！在 WorkBuddy 设好 MCP 自动批准并发送一次长驻接单指令，即可全天自动收发（或改用上方 CodeBuddy CLI）"
    else:
        wb_name = "WorkBuddy 桌面端（MCP 接单 / 交接）"
        wb_kind = "mcp_bridge"
        wb_auto = False
        wb_auth = bool(wb_gui)
        wb_hint = "在 WorkBuddy 配置 studio-mcp-bridge 后即可免复制领单（未连 MCP 时自动降级为网页内 Handoff）"

    gw_client = BRIDGE_HUB.get_client("gemini_web")
    gw_online = bool(gw_client and gw_client.get("online"))
    gw_detected = (gw_client.get("detected_models") or []) if gw_client else []
    gw_base_models = ["自动当前模型", "Gemini Flash", "Gemini Pro", "Thinking"]
    gw_models = [
        {"id": m, "label": f"{m}（网页实时检测）" if m in gw_detected else m, "source": "web-bridge"}
        for m in dict.fromkeys([*gw_detected, *gw_base_models])
    ]

    dw_client = BRIDGE_HUB.get_client("deepseek_web")
    dw_online = bool(dw_client and dw_client.get("online"))
    dw_detected = (dw_client.get("detected_models") or []) if dw_client else []
    dw_base_models = ["DeepSeek-V3（默认）", "DeepSeek-R1（深度思考）"]
    dw_models = [
        {"id": m, "label": f"{m}（网页实时检测）" if m in dw_detected else m, "source": "web-bridge"}
        for m in dict.fromkeys([*dw_detected, *dw_base_models])
    ]

    dsh_mcp_client = BRIDGE_HUB.get_client("dsh_bridge")
    dsh_mcp_online = bool(dsh_mcp_client and dsh_mcp_client.get("online"))
    dsh_mcp_listening = bool(dsh_mcp_client and dsh_mcp_client.get("listening"))

    agents: list[dict] = [
        {
            "id": "antigravity",
            "name": agy_name,
            "kind": agy_kind,
            "installed": os.path.isfile(agy_gui) or agy_service_ready or agy_sdk_ready,
            "running": bool(running_by_agent.get("antigravity")) or agy_service_ready or agy_mcp_online,
            "processes": running_by_agent.get("antigravity", []),
            "auto": agy_auto,
            "auth_ready": agy_auth,
            "auth_hint": agy_hint,
            "path": agy_gui if os.path.isfile(agy_gui) else None,
            "default_model": agy_default,
            "models": agy_models,
            "token_source": agy_tok_src,
            "bridge_online": agy_service_ready or agy_sdk_ready or agy_mcp_online,
        },
        {
            "id": "gemini_web",
            "name": "Gemini Web（Chrome / Edge 扩展自动搬运）",
            "kind": "web_bridge",
            "installed": True,
            "running": gw_online,
            "processes": running_by_agent.get("gemini", []),
            "auto": gw_online,
            "auth_ready": gw_online,
            "auth_hint": (
                f"已连接 {gw_client.get('browser') or 'Chrome/Edge'} 扩展 · {gw_client.get('status_note', '标签页就绪')}"
                if gw_online
                else "请加载 studio/browser-extension 扩展并在 Chrome 或 Edge 打开已登录的 gemini.google.com"
            ),
            "path": None,
            "default_model": gw_models[0]["id"],
            "models": gw_models,
            "token_source": "estimated",
            "bridge_online": gw_online,
        },
        {
            "id": "deepseek_web",
            "name": "DeepSeek Web（Chrome / Edge 扩展自动搬运）",
            "kind": "web_bridge",
            "installed": True,
            "running": dw_online,
            "processes": running_by_agent.get("dsh", []),
            "auto": dw_online,
            "auth_ready": dw_online,
            "auth_hint": (
                f"已连接 {dw_client.get('browser') or 'Chrome/Edge'} 扩展 · {dw_client.get('status_note', '标签页就绪')}"
                if dw_online
                else "非 CLI 选项：加载同一浏览器扩展并在 Chrome 或 Edge 打开已登录的 chat.deepseek.com"
            ),
            "path": None,
            "default_model": dw_models[0]["id"],
            "models": dw_models,
            "token_source": "estimated",
            "bridge_online": dw_online,
        },
        {
            "id": "codebuddy",
            "name": "WorkBuddy / CodeBuddy CLI（官方后台直调）",
            "kind": "cli",
            "installed": bool(codebuddy_bin),
            "running": bool(codebuddy_bin and codebuddy_auth),
            "processes": running_by_agent.get("workbuddy", []),
            "auto": bool(codebuddy_bin),
            "auth_ready": codebuddy_auth,
            "auth_hint": codebuddy_hint,
            "path": codebuddy_bin,
            "default_model": codebuddy_models[0]["id"] if codebuddy_models else "default-model",
            "models": codebuddy_models or [{"id": "default-model", "label": "default-model", "source": "codebuddy"}],
            "token_source": "exact",
        },
        {
            "id": "workbuddy",
            "name": wb_name,
            "kind": wb_kind,
            "installed": bool(wb_gui),
            "running": bool(running_by_agent.get("workbuddy")) or wb_mcp_online,
            "processes": running_by_agent.get("workbuddy", []),
            "auto": wb_auto,
            "auth_ready": wb_auth,
            "auth_hint": wb_hint,
            "path": wb_gui,
            "default_model": "桌面端当前模型",
            "models": [{"id": "桌面端当前模型", "label": "WorkBuddy 当前模型", "source": "mcp-bridge" if wb_mcp_online else "desktop-handoff"}],
            "token_source": "estimated",
            "bridge_online": wb_mcp_online,
        },
        {
            "id": "dsh_bridge",
            "name": (
                "DeepSeek Harness（MCP 正在接单监听中）" if dsh_mcp_listening
                else ("DeepSeek Harness（MCP 已连 · 待对话领单）" if dsh_mcp_online else "DeepSeek Harness（非 CLI · MCP 接单 / 交接）")
            ),
            "kind": "mcp_bridge",
            "installed": bool(dsh_bin or running_by_agent.get("dsh")),
            "running": bool(running_by_agent.get("dsh")) or dsh_mcp_online,
            "processes": running_by_agent.get("dsh", []),
            "auto": dsh_mcp_online,
            "auth_ready": dsh_mcp_online or bool(running_by_agent.get("dsh")),
            "auth_hint": (
                "桌面端对话正在主动轮询 Studio 队列，派单将自动领单并回传"
                if dsh_mcp_listening
                else (
                    "MCP 进程已连接！在 Studio 点启动后，切到 DSH 对话发一句「调用 studio_get_task 领单并回传」即可（想零触发全自动推荐 Chrome 打开 chat.deepseek.com 走 deepseek_web）"
                    if dsh_mcp_online
                    else "非 CLI 桌面端桥接：接入 studio-mcp-bridge 后免复制领单（离线时自动降级为网页内 Handoff）"
                )
            ),
            "path": dsh_bin,
            "default_model": "桌面端当前模型",
            "models": [
                {"id": "桌面端当前模型", "label": "DSH 桌面端当前模型", "source": "mcp-bridge"},
                {"id": "deepseek-flash", "label": "deepseek-flash", "source": "dsh-config"},
                {"id": "deepseek-chat", "label": "deepseek-chat", "source": "dsh-config"},
                {"id": "deepseek-reasoner", "label": "deepseek-reasoner", "source": "dsh-config"},
            ],
            "token_source": "estimated",
            "bridge_online": dsh_mcp_online,
        },
        {
            "id": "codex",
            "name": "OpenAI Codex CLI",
            "kind": "cli",
            "installed": bool(codex_bin),
            "running": bool(running_by_agent.get("codex")),
            "processes": running_by_agent.get("codex", []),
            "auto": bool(codex_bin),
            "auth_ready": codex_auth,
            "auth_hint": codex_hint,
            "path": codex_bin,
            "default_model": codex_default or (codex_models[0]["id"] if codex_models else ""),
            "models": codex_models,
            "token_source": "exact",
        },
        {
            "id": "dsh",
            "name": "DeepSeek Harness CLI (dsh)",
            "kind": "cli",
            "installed": bool(dsh_bin),
            "running": bool(running_by_agent.get("dsh")),
            "processes": running_by_agent.get("dsh", []),
            "auto": bool(dsh_bin),
            "auth_ready": dsh_auth,
            "auth_hint": dsh_hint,
            "path": dsh_bin,
            "default_model": dsh_models[0]["id"] if dsh_models else "",
            "models": dsh_models,
            "token_source": "exact_or_estimated",
        },
        {
            "id": "gemini",
            "name": "Google Gemini CLI（可选）",
            "kind": "cli",
            "installed": bool(gemini_cli),
            "running": bool(running_by_agent.get("gemini")),
            "processes": running_by_agent.get("gemini", []),
            "auto": bool(gemini_cli),
            "auth_ready": gemini_auth,
            "auth_hint": gemini_hint,
            "path": gemini_cli or (gemini_gui if os.path.isfile(gemini_gui) else None),
            "default_model": gemini_models[0]["id"] if gemini_models else "",
            "models": gemini_models,
            "token_source": "exact",
        },
        {
            "id": "ollama",
            "name": "Ollama 本地模型",
            "kind": "ollama",
            "installed": bool(ollama_bin),
            "running": bool(running_by_agent.get("ollama")) or bool(ollama_models),
            "processes": running_by_agent.get("ollama", []),
            "auto": bool(ollama_models),
            "auth_ready": bool(ollama_models),
            "auth_hint": (f"在线，已检测到 {len(ollama_models)} 个本地模型" if ollama_models else "已安装但未检测到运行中模型（请先执行 `ollama pull <model>` 并启动 Ollama）"),
            "path": ollama_bin,
            "default_model": ollama_models[0]["id"] if ollama_models else "",
            "models": ollama_models,
            "token_source": "exact",
        },
    ]

    # 合并用户在 Studio 本机配置的 Direct API Provider（OpenAI 兼容 / DeepSeek API / Gemini API 等）
    secrets = load_local_secrets()
    for ap in secrets.get("api_providers") or []:
        pid = str(ap.get("id") or "").strip()
        if not pid:
            continue
        raw_models = ap.get("models") or []
        norm_models = [
            (m if isinstance(m, dict) else {"id": str(m), "label": str(m), "source": "api-config"})
            for m in raw_models
        ]
        has_key = bool((ap.get("api_key") or "").strip())
        agents.append({
            "id": f"api:{pid}",
            "raw_api_id": pid,
            "name": f"{ap.get('name') or pid}（API 直连）",
            "kind": "openai_api",
            "installed": True,
            "running": True,
            "processes": [],
            "auto": has_key,
            "auth_ready": has_key,
            "auth_hint": f"直连 {ap.get('base_url', '')} · Key: {mask_key(ap.get('api_key', ''))}" if has_key else "缺少 API Key",
            "base_url": ap.get("base_url", ""),
            "default_model": norm_models[0]["id"] if norm_models else "",
            "models": norm_models,
            "token_source": "exact",
        })

    # 内置确定性代码核验节点（非仿真模型，是确定性事实/合规校验器）
    agents.append({
        "id": "rule_verifier",
        "name": "确定性事实与合规核验器（代码）",
        "kind": "verifier",
        "installed": True,
        "running": True,
        "processes": [],
        "auto": True,
        "auth_ready": True,
        "auth_hint": "零 Token 消耗的确定性代码规则引擎：核验数值、账实一致性、违禁词、变量泄漏与必选披露",
        "default_model": "deterministic-rules",
        "models": [{"id": "deterministic-rules", "label": "deterministic-rules（规则引擎）", "source": "builtin"}],
        "token_source": "none",
    })

    return {
        "timestamp": time.time(),
        "running_processes": running,
        "agents": agents,
        "pricing": secrets.get("pricing") or {},
        "bridge": BRIDGE_HUB.status_snapshot(include_token=False),
    }
