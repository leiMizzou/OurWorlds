#!/usr/bin/env python3
"""本机 launchd 服务控制面板（仅 127.0.0.1）。零第三方依赖。"""
import json
import os
import re
import socket
import subprocess

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REGISTRY_PATH = os.path.join(BASE_DIR, "services.json")
LAUNCH_AGENTS_DIR = os.path.expanduser("~/Library/LaunchAgents")
UID = os.getuid()
PANEL_LABEL = "app.ourworlds.service-panel"


def load_registry():
    with open(REGISTRY_PATH, encoding="utf-8") as f:
        return json.load(f)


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


def _run(*argv):
    return subprocess.run(list(argv), capture_output=True, text=True, timeout=15)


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
    if not is_allowed(label):
        raise ValueError(f"label not in registry: {label}")


def svc_start(label):
    """enable → bootstrap →（已加载则 kickstart）；若自启为关，随后再 disable 保持语义。"""
    _require_allowed(label)
    was_disabled = get_disabled_map().get(label, False)
    _run("launchctl", "enable", f"gui/{UID}/{label}")
    boot = _run("launchctl", "bootstrap", f"gui/{UID}", plist_path(label))
    if boot.returncode != 0:  # already bootstrapped → 直接拉起
        _run("launchctl", "kickstart", f"gui/{UID}/{label}")
    if was_disabled:
        _run("launchctl", "disable", f"gui/{UID}/{label}")


def svc_stop(label):
    _require_allowed(label)
    _run("launchctl", "bootout", f"gui/{UID}/{label}")


def svc_set_autostart(label, enabled):
    _require_allowed(label)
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
    _require_allowed(label)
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
            svc.update(service_status(svc["label"], disabled))
            svc["ports_open"] = [p for p in svc.get("ports", []) if port_open(p)]
    return reg
