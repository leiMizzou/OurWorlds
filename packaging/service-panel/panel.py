#!/usr/bin/env python3
"""本机 launchd 服务控制面板（仅 127.0.0.1）。零第三方依赖。"""
import json
import os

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
