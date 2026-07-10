#!/usr/bin/env python3
"""本机 launchd 服务控制面板（仅 127.0.0.1）。零第三方依赖。"""
import json
import os
import re
import socket
import subprocess
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REGISTRY_PATH = os.path.join(BASE_DIR, "services.json")
LAUNCH_AGENTS_DIR = os.path.expanduser("~/Library/LaunchAgents")
UID = os.getuid()
PANEL_LABEL = "app.ourworlds.service-panel"
COLIMA = "/opt/homebrew/bin/colima"
DOCKER = "/opt/homebrew/bin/docker"
# launchd 环境 PATH 不含 homebrew；colima 依赖 PATH 上的 limactl
DOCKER_ENV = {
    **os.environ,
    "DOCKER_CONTEXT": "colima",
    "PATH": "/opt/homebrew/bin:" + os.environ.get("PATH", "/usr/bin:/bin"),
}


def load_registry():
    with open(REGISTRY_PATH, encoding="utf-8") as f:
        return json.load(f)


def registry_entry(label):
    for c in load_registry()["categories"]:
        for s in c["services"]:
            if s["label"] == label:
                return s
    return None


def allowed_labels():
    return [s["label"] for c in load_registry()["categories"] for s in c["services"]]


def is_allowed(label):
    return label in allowed_labels()


def parse_disabled(text):
    """解析 `launchctl print-disabled gui/UID`。值兼容 disabled/enabled 与 true/false。"""
    out = {}
    for label, val in re.findall(r'"([^"]+)"\s*=>\s*(\w+)', text):
        out[label] = val in ("disabled", "true")
    return out


def parse_launchctl_list(returncode, text):
    """解析 `launchctl list <label>`：有 PID=运行；无 PID 但已加载=上次退出异常。"""
    if returncode != 0:
        return {"state": "stopped", "pid": None}
    m = re.search(r'"PID"\s*=\s*(\d+)', text)
    if m:
        return {"state": "running", "pid": int(m.group(1))}
    return {"state": "error", "pid": None}


def port_open(port, host="127.0.0.1", timeout=0.3):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _run(*argv, timeout=15, env=None, cwd=None):
    return subprocess.run(
        list(argv), capture_output=True, text=True, timeout=timeout, env=env, cwd=cwd
    )


# ---------- Docker（colima / compose）服务类型 ----------

def _compose(entry, *args, timeout=15):
    return _run(DOCKER, "compose", *args, timeout=timeout, env=DOCKER_ENV, cwd=entry["dir"])


def parse_compose_ps(text):
    """解析 `docker compose ps -a --format json`（每行一个 JSON 对象）。"""
    total = running = 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            c = json.loads(line)
        except ValueError:
            continue
        total += 1
        if c.get("State") == "running":
            running += 1
    return {"total": total, "running": running}


def colima_status():
    p = _run(COLIMA, "status", env=DOCKER_ENV)
    return {"state": "running" if p.returncode == 0 else "stopped", "pid": None}


def compose_status(entry):
    p = _compose(entry, "ps", "-a", "--format", "json")
    if p.returncode != 0:  # daemon 未运行（colima 停着）等
        return {"state": "stopped", "pid": None}
    n = parse_compose_ps(p.stdout)
    if n["running"] == 0:
        return {"state": "stopped", "pid": None}
    state = "running" if n["running"] == n["total"] else "error"
    return {"state": state, "pid": None, "containers": f'{n["running"]}/{n["total"]}'}


def docker_start(entry):
    kind = entry.get("kind")
    if kind == "colima":
        p = _run(COLIMA, "start", timeout=300, env=DOCKER_ENV)
    else:
        p = _compose(entry, "up", "-d", timeout=300)
    if p.returncode != 0:
        raise ValueError((p.stderr or p.stdout).strip()[-500:] or "启动失败")


def docker_stop(entry):
    kind = entry.get("kind")
    if kind == "colima":
        p = _run(COLIMA, "stop", timeout=180, env=DOCKER_ENV)
    else:
        p = _compose(entry, "down", timeout=180)
    if p.returncode != 0:
        raise ValueError((p.stderr or p.stdout).strip()[-500:] or "停止失败")


def docker_logs(entry):
    if entry.get("kind") == "colima":
        p = _run(COLIMA, "status", env=DOCKER_ENV)
        text = (p.stdout + p.stderr).strip()
    else:
        p = _compose(entry, "logs", "--tail", "50", "--no-color", timeout=30)
        text = p.stdout.strip() or p.stderr.strip()
    return {"logs": {"path": entry["label"], "lines": text.splitlines()[-80:]}}


def get_disabled_map():
    p = _run("launchctl", "print-disabled", f"gui/{UID}")
    return parse_disabled(p.stdout)


def service_status(label, disabled_map):
    p = _run("launchctl", "list", label)
    st = parse_launchctl_list(p.returncode, p.stdout)
    st["label"] = label
    st["autostart"] = not disabled_map.get(label, False)
    return st


def plist_path(label):
    return os.path.join(LAUNCH_AGENTS_DIR, label + ".plist")


def _require_allowed(label):
    entry = registry_entry(label)
    if entry is None:
        raise ValueError(f"label not in registry: {label}")
    return entry


def svc_start(label):
    """enable → bootstrap →（已加载则 kickstart）；若自启为关，随后再 disable 保持语义。"""
    entry = _require_allowed(label)
    if entry.get("kind") in ("colima", "compose"):
        return docker_start(entry)
    was_disabled = get_disabled_map().get(label, False)
    _run("launchctl", "enable", f"gui/{UID}/{label}")
    boot = _run("launchctl", "bootstrap", f"gui/{UID}", plist_path(label))
    if boot.returncode != 0:  # already bootstrapped → 直接拉起
        _run("launchctl", "kickstart", f"gui/{UID}/{label}")
    if was_disabled:
        _run("launchctl", "disable", f"gui/{UID}/{label}")


def svc_stop(label):
    entry = _require_allowed(label)
    if entry.get("kind") in ("colima", "compose"):
        return docker_stop(entry)
    _run("launchctl", "bootout", f"gui/{UID}/{label}")


def svc_set_autostart(label, enabled):
    entry = _require_allowed(label)
    if entry.get("kind") in ("colima", "compose"):
        raise ValueError("Docker 类服务不支持开机自启开关（保持默认关闭语义）")
    verb = "enable" if enabled else "disable"
    _run("launchctl", verb, f"gui/{UID}/{label}")


def tail_lines(path, n=50):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()[-n:]
    except OSError:
        return []


def svc_logs(label, n=50):
    """从服务 plist 读取 StandardOutPath/StandardErrorPath 并 tail。"""
    entry = _require_allowed(label)
    if entry.get("kind") in ("colima", "compose"):
        return docker_logs(entry)
    logs = {}
    for key in ("StandardOutPath", "StandardErrorPath"):
        p = _run("plutil", "-extract", key, "raw", "-o", "-", plist_path(label))
        if p.returncode == 0 and p.stdout.strip():
            path = p.stdout.strip()
            logs[key] = {"path": path, "lines": tail_lines(path, n)}
    return logs


def full_status():
    reg = load_registry()
    disabled = get_disabled_map()
    for cat in reg["categories"]:
        for svc in cat["services"]:
            kind = svc.get("kind")
            if kind == "colima":
                svc.update(colima_status())
            elif kind == "compose":
                svc.update(compose_status(svc))
            else:
                svc.update(service_status(svc["label"], disabled))
            svc["ports_open"] = [p for p in svc.get("ports", []) if port_open(p)]
    return reg


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # 静默访问日志
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/status":
            return self._json(full_status())
        if self.path.startswith("/api/logs?label="):
            label = urllib.parse.unquote(self.path.split("=", 1)[1])
            try:
                return self._json(svc_logs(label))
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
        if self.path == "/":
            with open(os.path.join(BASE_DIR, "index.html"), "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        try:
            payload = json.loads(self.rfile.read(n) or b"{}")
            label = payload.get("label", "")
            if self.path == "/api/start":
                svc_start(label)
            elif self.path == "/api/stop":
                svc_stop(label)
            elif self.path == "/api/autostart":
                svc_set_autostart(label, bool(payload.get("enabled")))
            else:
                return self._json({"error": "not found"}, 404)
            return self._json({"ok": True})
        except ValueError as e:
            return self._json({"error": str(e)}, 400)


def make_server(port=8100):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8100
    print(f"service-panel on http://127.0.0.1:{port}")
    make_server(port).serve_forever()
