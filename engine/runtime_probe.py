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

    agents: list[dict] = [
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
            "name": "DeepSeek Harness (dsh)",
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
            "name": "Google Gemini CLI",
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
        {
            "id": "antigravity",
            "name": "Antigravity（桌面端交接）",
            "kind": "handoff",
            "installed": os.path.isfile(agy_gui),
            "running": bool(running_by_agent.get("antigravity")),
            "processes": running_by_agent.get("antigravity", []),
            "auto": False,
            "auth_ready": os.path.isfile(agy_gui),
            "auth_hint": "桌面 GUI 无公开无头 API：实时监控运行状态，通过网页内交互式 Handoff 协同（Token 按字符估算）",
            "path": agy_gui if os.path.isfile(agy_gui) else None,
            "default_model": "桌面端当前模型",
            "models": [{"id": "桌面端当前模型", "label": "桌面端当前所选模型（手动记录）", "source": "desktop-handoff"}],
            "token_source": "estimated",
        },
        {
            "id": "workbuddy",
            "name": "WorkBuddy AI（桌面端交接）",
            "kind": "handoff",
            "installed": bool(wb_gui),
            "running": bool(running_by_agent.get("workbuddy")),
            "processes": running_by_agent.get("workbuddy", []),
            "auto": False,
            "auth_ready": bool(wb_gui),
            "auth_hint": "桌面 GUI 无公开无头 API：实时监控运行状态，通过网页内交互式 Handoff 协同（Token 按字符估算）",
            "path": wb_gui,
            "default_model": "桌面端当前模型",
            "models": [{"id": "桌面端当前模型", "label": "桌面端当前所选模型（手动记录）", "source": "desktop-handoff"}],
            "token_source": "estimated",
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
    }
