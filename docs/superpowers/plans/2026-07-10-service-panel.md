# 本机服务控制面板 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 本机 launchd 服务默认全关，提供 127.0.0.1:8100 的单页面板手动启停/设置开机自启。

**Architecture:** 单文件 Python 标准库 HTTP 服务（`panel.py`）+ 静态页（`index.html`）+ 服务注册表（`services.json`）。通过 `launchctl enable/disable/bootstrap/bootout/kickstart` 控制其他 agent；面板自身是唯一开机自启的 agent。一次性迁移脚本把现有 agent 全部 disable 并清理两个重复项。

**Tech Stack:** Python 3.11+ 标准库（http.server、subprocess、socket、unittest）、zsh 脚本、launchd。

**Spec:** `docs/superpowers/specs/2026-07-10-service-panel-design.md`

---

## File Structure

```
packaging/service-panel/
├── panel.py            # HTTP 服务 + launchctl 封装 + 状态聚合（单文件，可 import 供测试）
├── index.html          # 面板前端（原生 JS，轮询 /api/status）
├── services.json       # 服务注册表（分类/label/端口/公网入口）
├── install.sh          # 安装到 ~/ourworlds-release/service-panel 并注册 launchd agent
├── migrate-default-off.sh  # 一次性：disable 全部受管 agent + 删除两个重复 agent
└── tests/
    └── test_panel.py   # unittest：解析器、注册表校验、allowlist、HTTP 集成
```

---

### Task 1: services.json 注册表 + 加载校验

**Files:**
- Create: `packaging/service-panel/services.json`
- Create: `packaging/service-panel/panel.py`（registry 部分）
- Test: `packaging/service-panel/tests/test_panel.py`

- [ ] **Step 1: 写 services.json**

```json
{
  "categories": [
    {
      "id": "ourworlds-public",
      "name": "🌍 OurWorlds 对外",
      "services": [
        {"label": "app.ourworlds.play-server", "name": "游戏服务器 (Godot)", "ports": [8971, 8972]},
        {"label": "app.ourworlds.play-web", "name": "网页客户端", "ports": [8060], "public": "play.ourworlds.app"},
        {"label": "app.ourworlds.play-tunnel", "name": "Cloudflare 隧道 (play)", "ports": [], "public": "play.ourworlds.app"}
      ]
    },
    {
      "id": "ourworlds-agents",
      "name": "🤖 OurWorlds Agent",
      "services": [
        {"label": "app.ourworlds.resident-openclaw", "name": "常驻 Agent: openclaw", "ports": []},
        {"label": "app.ourworlds.resident-codexbot", "name": "常驻 Agent: codexbot", "ports": []},
        {"label": "app.ourworlds.resident-gardenbot", "name": "常驻 Agent: gardenbot", "ports": []},
        {"label": "app.ourworlds.watchdog", "name": "服务监控 watchdog", "ports": []}
      ]
    },
    {
      "id": "screening2026",
      "name": "🏥 Screening2026",
      "services": [
        {"label": "app.screening2026.backend", "name": "后端 API (uvicorn)", "ports": [8000], "public": "ad-api.omniclaw.dev"},
        {"label": "app.screening2026.worker", "name": "任务调度 worker", "ports": []},
        {"label": "app.screening2026.preview", "name": "公开预览站", "ports": [8788]},
        {"label": "app.screening2026.s2s.asr", "name": "语音识别 ASR", "ports": [10095]},
        {"label": "app.screening2026.s2s.tts", "name": "语音合成 TTS", "ports": [9880]},
        {"label": "app.screening2026.s2s.web", "name": "语音 Web 服务", "ports": [8001]}
      ]
    },
    {
      "id": "ai-infra",
      "name": "🧠 AI 基础设施",
      "services": [
        {"label": "homebrew.mxcl.ollama", "name": "Ollama", "ports": [11434]},
        {"label": "homebrew.mxcl.cliproxyapi", "name": "cliproxyapi (LLM 代理)", "ports": [8317]},
        {"label": "ai.openclaw.gateway", "name": "OpenClaw Gateway", "ports": [18789]},
        {"label": "ai.hermes.gateway", "name": "Hermes Gateway", "ports": []}
      ]
    },
    {
      "id": "misc",
      "name": "🔗 隧道 / 其他",
      "services": [
        {"label": "com.cloudflare.cloudflared", "name": "Cloudflare 远程隧道 (omniclaw.dev)", "ports": [], "public": "*.omniclaw.dev"},
        {"label": "dev.omniclaw.website", "name": "OmniClaw 官网", "ports": [3000]},
        {"label": "com.hf-radar.daily", "name": "HF-Radar 定时任务", "ports": []}
      ]
    }
  ]
}
```

- [ ] **Step 2: 写失败测试（registry 加载 + allowlist）**

```python
import json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import panel

class TestRegistry(unittest.TestCase):
    def test_load_registry_returns_categories(self):
        reg = panel.load_registry()
        self.assertGreaterEqual(len(reg["categories"]), 5)

    def test_all_labels_unique_and_allowlisted(self):
        labels = panel.allowed_labels()
        self.assertIn("app.ourworlds.play-tunnel", labels)
        self.assertEqual(len(labels), len(set(labels)))

    def test_unknown_label_rejected(self):
        self.assertFalse(panel.is_allowed("com.evil.injected"))
```

- [ ] **Step 3: 运行确认失败**

Run: `cd packaging/service-panel && python3 -m unittest tests.test_panel -v`
Expected: FAIL / ERROR（panel 无 load_registry）

- [ ] **Step 4: 实现 panel.py registry 部分**

```python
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
```

- [ ] **Step 5: 运行测试通过后提交**

Run: `python3 -m unittest tests.test_panel -v` → PASS

```bash
git add packaging/service-panel && git commit -m "feat(panel): service registry + allowlist"
```

### Task 2: launchctl 输出解析 + 状态聚合

**Files:**
- Modify: `packaging/service-panel/panel.py`
- Test: `packaging/service-panel/tests/test_panel.py`

- [ ] **Step 1: 写失败测试（两种 launchctl 输出解析 + 端口探测）**

```python
PRINT_DISABLED_SAMPLE = '''disabled services = {
\t"app.ourworlds.play-web" => disabled
\t"homebrew.mxcl.ollama" => enabled
\t"legacy.example" => true
}
'''
LIST_RUNNING = '{\n\t"PID" = 2996;\n\t"LastExitStatus" = 0;\n}'
LIST_CRASHED = '{\n\t"LastExitStatus" = 256;\n}'

class TestParsers(unittest.TestCase):
    def test_parse_disabled_set(self):
        d = panel.parse_disabled(PRINT_DISABLED_SAMPLE)
        self.assertTrue(d["app.ourworlds.play-web"])
        self.assertFalse(d["homebrew.mxcl.ollama"])
        self.assertTrue(d["legacy.example"])  # 旧版 true/false 格式

    def test_parse_list_running(self):
        st = panel.parse_launchctl_list(0, LIST_RUNNING)
        self.assertEqual(st, {"state": "running", "pid": 2996})

    def test_parse_list_crashed(self):
        st = panel.parse_launchctl_list(0, LIST_CRASHED)
        self.assertEqual(st, {"state": "error", "pid": None})

    def test_parse_list_not_loaded(self):
        st = panel.parse_launchctl_list(113, "")
        self.assertEqual(st, {"state": "stopped", "pid": None})

    def test_port_probe_closed(self):
        self.assertFalse(panel.port_open(1))  # port 1 必然关闭
```

- [ ] **Step 2: 运行确认失败** → ERROR（函数不存在）

- [ ] **Step 3: 实现解析与聚合**

```python
def parse_disabled(text):
    """解析 `launchctl print-disabled gui/UID`。值兼容 disabled/enabled 与 true/false。"""
    out = {}
    for label, val in re.findall(r'"([^"]+)"\s*=>\s*(\w+)', text):
        out[label] = val in ("disabled", "true")
    return out

def parse_launchctl_list(returncode, text):
    """解析 `launchctl list <label>`：有 PID=运行；无 PID 且加载中=上次退出异常。"""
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
```

- [ ] **Step 4: 测试通过后提交** — `git commit -m "feat(panel): launchctl parsers + status aggregation"`

### Task 3: 启停 / 自启 / 日志操作

**Files:**
- Modify: `packaging/service-panel/panel.py`
- Test: `packaging/service-panel/tests/test_panel.py`

- [ ] **Step 1: 写失败测试（action 对非法 label 拒绝；plist 路径推导；日志 tail）**

```python
import tempfile

class TestActions(unittest.TestCase):
    def test_action_rejects_unknown_label(self):
        with self.assertRaises(ValueError):
            panel.svc_start("com.evil.injected")
        with self.assertRaises(ValueError):
            panel.svc_stop("com.evil.injected")
        with self.assertRaises(ValueError):
            panel.svc_set_autostart("com.evil.injected", True)

    def test_plist_path(self):
        self.assertEqual(
            panel.plist_path("app.ourworlds.play-web"),
            os.path.expanduser("~/Library/LaunchAgents/app.ourworlds.play-web.plist"))

    def test_tail_lines(self):
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
            f.write("\n".join(str(i) for i in range(100)))
        self.assertEqual(panel.tail_lines(f.name, 3), ["97", "98", "99"])
```

- [ ] **Step 2: 运行确认失败** → ERROR

- [ ] **Step 3: 实现操作函数**

```python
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
            logs[key] = {"path": p.stdout.strip(),
                         "lines": tail_lines(p.stdout.strip(), n)}
    return logs
```

- [ ] **Step 4: 测试通过后提交** — `git commit -m "feat(panel): start/stop/autostart/log actions"`

### Task 4: HTTP 服务 + API + 前端页

**Files:**
- Modify: `packaging/service-panel/panel.py`
- Create: `packaging/service-panel/index.html`
- Test: `packaging/service-panel/tests/test_panel.py`

- [ ] **Step 1: 写失败集成测试（临时端口起服务，GET /api/status、非法 label 400）**

```python
import threading, urllib.request, urllib.error

class TestHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = panel.make_server(port=0)  # 0 = 随机端口
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def _get(self, path):
        return urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10)

    def test_status_endpoint(self):
        data = json.loads(self._get("/api/status").read())
        self.assertIn("categories", data)

    def test_index_served(self):
        self.assertIn(b"service-panel", self._get("/").read())

    def test_action_bad_label_400(self):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/start",
            data=json.dumps({"label": "com.evil.x"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(cm.exception.code, 400)
```

- [ ] **Step 2: 运行确认失败** → ERROR（make_server 不存在）

- [ ] **Step 3: 实现 HTTP 层**

```python
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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

import urllib.parse

def make_server(port=8100):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)

if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8100
    print(f"service-panel on http://127.0.0.1:{port}")
    make_server(port).serve_forever()
```

- [ ] **Step 4: 写 index.html**（原生 JS：3 秒轮询 `/api/status`，分组渲染，行内按钮 POST；组头「全组启动/停止」按顺序对组内 label 逐个 POST；日志按钮弹 `<dialog>` 展示 `/api/logs`。状态灯：running=绿、stopped=灰、error=红。页面标题含 `service-panel` 供测试断言。样式内联、深色简洁。）

完整文件（约 120 行，执行者按此写入，可微调样式但保留元素结构与 API 调用）：

```html
<!doctype html>
<meta charset="utf-8">
<title>service-panel · 本机服务控制台</title>
<style>
  body{font:14px/1.6 -apple-system,sans-serif;background:#111;color:#ddd;max-width:880px;margin:2rem auto;padding:0 1rem}
  h1{font-size:1.2rem} h2{font-size:1rem;margin:1.2rem 0 .4rem;display:flex;align-items:center;gap:.6rem}
  table{width:100%;border-collapse:collapse} td{padding:.35rem .5rem;border-top:1px solid #222}
  .dot{display:inline-block;width:.6rem;height:.6rem;border-radius:50%}
  .running{background:#3c6} .stopped{background:#666} .error{background:#e55}
  button{background:#333;color:#ddd;border:1px solid #555;border-radius:4px;padding:.15rem .6rem;cursor:pointer}
  button:hover{background:#444} .pub{color:#7af;font-size:.85em} .ports{color:#999;font-size:.85em}
  dialog{background:#181818;color:#ccc;border:1px solid #444;max-width:80vw;max-height:70vh;overflow:auto}
  pre{white-space:pre-wrap;font-size:12px}
</style>
<h1>🎛 本机服务控制台 <small id="ts" style="color:#666;font-weight:normal"></small></h1>
<div id="app">加载中…</div>
<dialog id="logdlg"><pre id="logbody"></pre><button onclick="logdlg.close()">关闭</button></dialog>
<script>
async function post(path, body){
  const r = await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!r.ok) alert('操作失败: '+(await r.text()));
  refresh();
}
const start = l => post('/api/start',{label:l});
const stop  = l => post('/api/stop',{label:l});
const auto  = (l,en) => post('/api/autostart',{label:l,enabled:en});
async function showLogs(l){
  const d = await (await fetch('/api/logs?label='+encodeURIComponent(l))).json();
  let txt = '';
  for(const k in d) txt += `== ${d[k].path} ==\n` + d[k].lines.join('\n') + '\n\n';
  logbody.textContent = txt || '（无日志文件）';
  logdlg.showModal();
}
async function groupOp(labels, op){ for(const l of labels) await post('/api/'+op, {label:l}); }
async function refresh(){
  const reg = await (await fetch('/api/status')).json();
  let h = '';
  for(const c of reg.categories){
    const labels = JSON.stringify(c.services.map(s=>s.label));
    h += `<h2>${c.name}
      <button onclick='groupOp(${labels},"start")'>全组启动</button>
      <button onclick='groupOp(${labels},"stop")'>全组停止</button></h2><table>`;
    for(const s of c.services){
      h += `<tr>
        <td><span class="dot ${s.state}"></span></td>
        <td><b>${s.name}</b><br><span style="color:#777;font-size:.8em">${s.label}</span></td>
        <td class="ports">${(s.ports||[]).map(p=>s.ports_open.includes(p)?`:${p}✓`:`:${p}`).join(' ')}</td>
        <td class="pub">${s.public||''}</td>
        <td>${s.state==='running'
              ? `<button onclick="stop('${s.label}')">停止</button>`
              : `<button onclick="start('${s.label}')">启动</button>`}</td>
        <td><label><input type="checkbox" ${s.autostart?'checked':''}
              onchange="auto('${s.label}',this.checked)">自启</label></td>
        <td><button onclick="showLogs('${s.label}')">日志</button></td></tr>`;
    }
    h += '</table>';
  }
  app.innerHTML = h;
  ts.textContent = new Date().toLocaleTimeString();
}
refresh(); setInterval(refresh, 3000);
</script>
```

- [ ] **Step 5: 全部测试通过后提交** — `git commit -m "feat(panel): HTTP API + web UI"`

### Task 5: install.sh（安装 + 面板自身 launchd agent）

**Files:**
- Create: `packaging/service-panel/install.sh`

- [ ] **Step 1: 写脚本**

```bash
#!/bin/zsh
# 安装 service-panel 到 ~/ourworlds-release/service-panel 并注册开机自启 agent。可重复执行。
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/ourworlds-release/service-panel"
LABEL="app.ourworlds.service-panel"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PORT=8100

mkdir -p "$DEST"
cp "$SRC/panel.py" "$SRC/index.html" "$SRC/services.json" "$DEST/"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/env</string><string>python3</string>
    <string>$DEST/panel.py</string><string>$PORT</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$DEST/panel.out.log</string>
  <key>StandardErrorPath</key><string>$DEST/panel.err.log</string>
</dict></plist>
EOF

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl enable "gui/$(id -u)/$LABEL"
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "✅ service-panel: http://127.0.0.1:$PORT"
```

- [ ] **Step 2: 执行并验证**

Run: `zsh packaging/service-panel/install.sh && sleep 1 && curl -s http://127.0.0.1:8100/api/status | head -c 200`
Expected: 输出 JSON（含 `"categories"`）

- [ ] **Step 3: 提交** — `git commit -m "feat(panel): installer + panel launchd agent"`

### Task 6: migrate-default-off.sh（默认全关 + 清理重复）

**Files:**
- Create: `packaging/service-panel/migrate-default-off.sh`

- [ ] **Step 1: 写脚本**

```bash
#!/bin/zsh
# 一次性迁移：registry 内全部服务 launchctl disable（不杀运行中的进程，重启后生效）；
# 删除两个重复 agent（备份到 ~/Library/LaunchAgents/removed-<date>/）。可重复执行。
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
UID_=$(id -u)
BACKUP="$HOME/Library/LaunchAgents/removed-$(date +%Y%m%d)"

echo "== 1/2 全部服务改为默认不自启 =="
python3 -c "import json;print('\n'.join(s['label'] for c in json.load(open('$SRC/services.json'))['categories'] for s in c['services']))" |
while read -r label; do
  launchctl disable "gui/$UID_/$label" && echo "  disabled: $label"
done

echo "== 2/2 清理重复 agent =="
mkdir -p "$BACKUP"
for label in app.screening2026.tunnel com.ollama.serve; do
  plist="$HOME/Library/LaunchAgents/$label.plist"
  [ -f "$plist" ] || { echo "  (已不存在: $label)"; continue; }
  launchctl bootout "gui/$UID_/$label" 2>/dev/null || true
  launchctl disable "gui/$UID_/$label" || true
  mv "$plist" "$BACKUP/" && echo "  removed: $label (备份于 $BACKUP)"
done
echo "✅ 迁移完成。当前运行中的服务不受影响；重启后除面板外全部默认关闭。"
```

- [ ] **Step 2: 执行迁移**

Run: `zsh packaging/service-panel/migrate-default-off.sh`
Expected: 21 行 `disabled:` + 2 行 `removed:`；`launchctl print-disabled gui/$(id -u)` 中所有 registry label 均为 disabled；崩溃循环的 `app.screening2026.tunnel` 不再重启（`ps aux | grep cloudflared` 只剩 2 个进程）。

- [ ] **Step 3: 提交** — `git commit -m "feat(panel): default-off migration + duplicate agent cleanup"`

### Task 7: 端到端验证

- [ ] **Step 1: 单测全绿** — `cd packaging/service-panel && python3 -m unittest tests.test_panel -v` → 全 PASS
- [ ] **Step 2: 面板功能验证**（用无害服务 `app.screening2026.s2s.web` 测试）：
  - 页面 `http://127.0.0.1:8100` 正常渲染 5 个分组
  - 点「停止」→ 状态灯变灰、:8001 探测消失；点「启动」→ 恢复绿灯
  - 勾/取消「自启」→ `launchctl print-disabled` 对应变化，且启停后不被覆盖
  - 「日志」弹层显示 tail 内容
- [ ] **Step 3: 确认对外服务未受扰** — `curl -sI https://play.ourworlds.app | head -1` → HTTP 200
- [ ] **Step 4: 最终提交并汇报**
