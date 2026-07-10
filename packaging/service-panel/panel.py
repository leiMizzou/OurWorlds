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


def full_status():
    reg = load_registry()
    disabled = get_disabled_map()
    for cat in reg["categories"]:
        for svc in cat["services"]:
            svc.update(service_status(svc["label"], disabled))
            svc["ports_open"] = [p for p in svc.get("ports", []) if port_open(p)]
    return reg
