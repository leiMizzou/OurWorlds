# 本机服务控制面板（Service Panel）设计

日期：2026-07-10
状态：已与用户确认

## 背景与目标

本机（Mac）共有 22 个用户级 launchd agent，几乎全部 `RunAtLoad=true` 开机自启，
其中两条 Cloudflare Tunnel 对公网提供服务。用户希望反转默认：

1. **所有服务默认关闭**（包括对外的 play.ourworlds.app 全家桶）——重启后只有管理面板自身在跑。
2. 通过一个**仅本机访问**的简单网页，手动启/停单个服务或整组服务。
3. 每个服务可单独设置**开机自启**开关（改 launchd 持久化状态）。

用户已确认：迁移时顺手删除两个重复 agent（崩溃循环的 `app.screening2026.tunnel`、
重复的 `com.ollama.serve`）。

## 方案

独立单文件 Python 面板（纯标准库，零依赖），绑定 `127.0.0.1:8100`，
自己注册为唯一开机自启的 launchd agent（`app.ourworlds.service-panel`）。
排除了「集成进 serve_web.py admin 面板」方案（serve_web 自身是被管理对象，鸡生蛋问题）。

## 组件

代码位于本仓库 `packaging/service-panel/`：

| 文件 | 职责 |
|---|---|
| `panel.py` | HTTP 服务 + 页面 + launchctl 封装，单文件，仅标准库 |
| `services.json` | 服务注册表：label、分类、中文名、描述、端口、公网入口、日志路径 |
| `install.sh` | 安装到 `~/ourworlds-release/service-panel/` 并注册面板自身的 launchd agent |
| `migrate-default-off.sh` | 一次性迁移：disable 全部受管 agent（除面板），删除两个重复 agent |

## 服务分类（services.json 初始内容）

- **🌍 OurWorlds 对外**：play-server (Godot :8971)、play-web (:8060)、play-tunnel (play.ourworlds.app)
- **🤖 OurWorlds Agent**：resident-openclaw、resident-codexbot、resident-gardenbot、watchdog
- **🏥 Screening2026**：backend (:8000)、worker、preview (:8788)、s2s-asr (:10095)、s2s-tts (:9880)、s2s-web (:8001)
- **🧠 AI 基础设施**：ollama (homebrew.mxcl.ollama, :11434)、cliproxyapi (:8317)、openclaw gateway (:18789)、hermes gateway
- **🔗 隧道/其他**：cloudflared 远程隧道 (omniclaw.dev 系列)、omniclaw website (:3000)、hf-radar daily（定时任务）

不纳入：系统级/App 自带项（GoogleUpdater、keystone、1.1.1.1 helper 等）。

## 控制机制（launchctl，不改动各服务 plist 内容）

- **立即启动**：`launchctl enable gui/UID/label` → `bootstrap gui/UID <plist>`；
  若该服务「开机自启」为关，bootstrap 后立即再次 `disable`（不影响已运行实例，仅影响下次登录）。
- **立即停止**：`launchctl bootout gui/UID/label`（可压住 KeepAlive）。
- **开机自启开关**：`launchctl enable / disable`（持久化于 launchd disabled 表，重启生效）；
  当前状态从 `launchctl print-disabled gui/UID` 读取。
- **运行状态**：`launchctl list <label>`（有 PID = 运行中；无 PID 且 status≠0 = 上次退出失败/崩溃循环）
  + 注册表中声明端口的 TCP 探测。

## 页面

单页，按分类分组。每服务一行：状态灯（运行/停止/异常）、端口、公网域名（如有）、
`启动/停止` 按钮、`开机自启` 复选开关、`日志`（尾部 50 行弹层）。
组头提供「全组启动 / 全组停止」。状态每 3 秒轮询刷新。无鉴权（仅 127.0.0.1）。

## 安全

- 仅绑定 127.0.0.1；写操作走 POST。
- 只接受 services.json 中登记的 label（allowlist），subprocess 固定 argv、不经 shell。

## 迁移脚本行为（migrate-default-off.sh）

1. `launchctl disable` 全部受管 agent（面板自身除外）——**不杀正在运行的进程**，
   当前对外服务不受影响，重启电脑后才体现「默认全关」。
2. `bootout` 并删除 `app.screening2026.tunnel.plist`（与 com.cloudflare.cloudflared 同 token，
   因 metrics 端口 20241 冲突崩溃循环）。
3. `bootout` 并删除 `com.ollama.serve.plist`（与 homebrew.mxcl.ollama 重复，保留 homebrew 版）。
4. 删除前将两个 plist 备份到 `~/Library/LaunchAgents/removed-YYYYMMDD/`。

## 测试

- 单测：registry 解析、launchctl 输出解析（print-disabled / list）、allowlist 校验。
- 手动验证：面板启停一个无害服务（如 s2s-web）、自启开关在 print-disabled 中生效、
  日志弹层可读、组操作正确。

## 不做（YAGNI）

- 定时启停计划、局域网/公网访问与鉴权、服务依赖编排、指标图表。
