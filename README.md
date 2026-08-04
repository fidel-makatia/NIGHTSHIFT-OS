# NightShift OS

**An agentic operating layer for Arm Linux. A local Llama runs the server; you operate it — and it operates itself — in natural language. GPU-free, on-prem, air-gap-ready.**

![arch](https://img.shields.io/badge/arch-arm64%20(Neoverse%2FGraviton%2FCobalt)-0d1117)
![gpu](https://img.shields.io/badge/GPU-not%20required-5ed682)
![data](https://img.shields.io/badge/data-stays%20on%20box-56b6e0)
![license](https://img.shields.io/badge/license-Apache--2.0-e87846)

---

NightShift OS turns a stock Arm Linux server into a system you **talk to** and that **runs itself**. A local flagship-Llama model is a first-class system service — like `sshd` or `cron` — and three interfaces sit on top of it:

- **`nsh`** — a natural-language operations shell (ask, it investigates and acts, with approval).
- **A web console** — operate the box from the browser; watch the agent reason live.
- **A background agent runtime** — scheduled, autonomous jobs that do routine ops work and report to **email, Microsoft Teams, or Slack**.

Everything runs on the machine's own CPU. No prompts, data, or telemetry leave the box.

## What this is (and isn't)

NightShift OS is an **agentic server/appliance layer for Arm Linux** — a resident local LLM + agents
as first-class OS infrastructure. Deploy it two ways: as an **overlay on your existing distro**
(`install.sh` on Ubuntu/Debian — nothing rebuilt), or as a **bootable appliance image** (`image/`).
It is a Linux *distribution/appliance*, **not** a general-purpose desktop OS out to replace
Ubuntu/Windows/macOS — the innovation is the agentic operating layer, not the kernel. That focus is
deliberate: it reaches every Arm server you already run without a multi-year driver/desktop/QA effort.

## Why it exists

Enterprises run large Arm CPU fleets (Azure Cobalt, AWS Graviton, Ampere) for general compute, and they have workloads that cannot touch a third-party API — regulated, classified, or air-gapped. NightShift OS gives every such server a **resident, private SRE**: it triages incidents, audits itself, and files reports, without a GPU and without egress.

## What you get

| Component | What it does |
|---|---|
| `nightshift-llm` | local llama.cpp server (KleidiAI i8mm), loopback-only, the model behind everything |
| `nsh` | CLI agent — natural-language ops, **safe by default**, fully audited |
| `nightshift-web` | browser console on `:8088` — live agent stream, in-browser approve/deny, health strip |
| `nightshift-agentd` | **background agent runtime** — scheduled autonomous jobs → email / Teams / Slack |
| connectors | `email` (SMTP+IMAP), `teams`, `slack`, `github` (files issues), generic `webhook` |
| containers | rootless **Podman** baked in + `nsdev` for ephemeral dev/test containers ([DEVOPS.md](DEVOPS.md)) |
| DevOps agents | agents understand git / containers / k8s / builds / IaC; background jobs for container-health, image-disk, CI-failure triage |
| `nightshift-ci` | on-prem, container-native CI on `:8090` — webhook → build/test in a clean container → **agent root-causes failures** → GitHub/Slack/Teams |
| `nightshift-term` | **agentic terminal** in the browser on `:8091` — xterm.js over a PTY running the `nsh` agent shell |
| `distro/` | reproducible builder for a bootable NightShift OS image with all of the above baked in |

## Quickstart

```bash
git clone https://github.com/fidel-makatia/NIGHTSHIFT-OS
cd NIGHTSHIFT-OS
sudo ./install.sh                 # flagship: Llama-4-Maverick Q4_0 (KleidiAI i8mm)
sudo ./install.sh --model qwen30b # lighter, snappier tier (30B MoE, 3B active)

nsh "why is the root disk filling up?"     # ask the OS
# open http://<host>:8088                  # or use the browser console
```

## The three interfaces

### 1. `nsh` — the natural-language shell
```
$ nsh "how much disk and memory is in use, and the top 3 processes by memory?"
[1] I'll check df -h, free -m, and ps aux --sort=-%mem.
    read $ df -h; free -m; ps aux --sort=-%mem | head -4
answer: 7% root, 41% on /data; 25 GB of 675 GB RAM used; top process llama-server (34.9 GB).
        The system is healthy with no resource constraints.
```
Read-only diagnostics run automatically; state changes require an explicit `y`; a hard deny-list blocks catastrophic commands; every action is written to an audit log. See [`DEMO.md`](DEMO.md).

### 2. The web console
A browser GUI (`:8088`) where you type intent and watch the agent stream its reasoning, with **Approve / Deny** buttons for any state change and a live disk/memory/load strip. Single-file, stdlib-only ([`nightshift-web.py`](nightshift-web.py)).

### 3. Background agents — the enterprise layer
`nightshift-agentd` is **cron for agents**: each job is an objective in plain English on a schedule, worked out by the local model and reported through your connectors. See [`ENTERPRISE.md`](ENTERPRISE.md).

```json
{ "name": "morning-health-report", "schedule": {"daily_at": "07:00"},
  "task": "Produce a morning health report: disk, memory, load, failed units, top processes. Flag anything that needs attention.",
  "deliver": ["ops-email", "ops-teams"], "mode": "readonly" }
```

Ships with jobs for morning health reports, failed-unit watches, disk-pressure watches, security port audits, and overnight log triage ([`enterprise/agents.example.json`](enterprise/agents.example.json)). Connectors are configured once ([`enterprise/connectors.example.json`](enterprise/connectors.example.json)); secrets come from the environment, never the JSON.

**Autonomy is safe by construction:** background jobs default to `mode: readonly` — the agent investigates on its own but will not change state unattended; it writes the recommended action into the report instead. Closed-loop remediation (`mode: auto`) is opt-in per job and still bounded by the deny-list.

## DevOps OS (for software-engineering teams)

NightShift OS is container-capable out of the box (rootless **Podman**) with **DevOps-aware agents**.
Read-only inspection of git, containers, Kubernetes, builds, and IaC runs automatically; deploys and
other state changes stay gated.

```bash
nsdev test                                   # run the suite in a clean container
nsh "which containers are unhealthy and why?"
nsh "what changed in this repo since the last tag?"
```

Background DevOps agents ship ready: `container-health-watch`, `image-disk-audit`,
`deploy-endpoints-watch`, and `ci-failure-triage` (which can file a **GitHub issue**).

It also ships **container-native CI** (`nightshift-ci`, `:8090`) — a git webhook triggers a
build/test in a clean container and an agent root-causes any failure — and an **agentic terminal**
(`nightshift-term`, `:8091`) — a real browser terminal whose shell is the `nsh` agent. Full details
in [`DEVOPS.md`](DEVOPS.md). On-prem, no code or logs leave the box — usable where SaaS DevOps
assistants can't go.

## Security & compliance

- **No egress.** The model server binds `127.0.0.1`; prompts and data never leave the host.
- **Safe by default, enforced by the kernel.** Every command is classified read / mutate / deny (mutations need approval; `rm -rf /`-class commands blocked) **and** runs inside an OS-enforced sandbox — read-only filesystem, no network, no privilege escalation, writes only to an allowlist — so even a misclassified or `sudo`-escalating command can't escape policy. Details + proof in [`POLICY.md`](POLICY.md).
- **Auditable.** Every task, command, decision, and delivery is timestamped to an append-only audit log.
- **Least privilege.** `nightshift-agentd` runs with `ProtectHome=read-only` and `NoNewPrivileges`; secrets live in a root-only `EnvironmentFile`.
- **Air-gap ready.** A model is baked into the image; the OS is fully functional with no network.

## Build the bootable distro

Two real paths: **[`distro/`](distro/README.md)** — `build-nightshift-os.sh` builds an Ubuntu-noble arm64 rootfs with the model, agent, web console, CI, and background runtime baked in as systemd services (proven to boot via `systemd-nspawn`). **[`image/`](image/README.md)** — an [`mkosi`](https://github.com/systemd/mkosi) project that builds a **standalone-bootable UEFI disk image** (GPT + ESP + systemd-boot + its own kernel), **booted as a VM in QEMU under UEFI firmware all the way to the NightShift OS login shell** (capture in `image/README.md`). **[`image-gp/`](image-gp/README.md)** — a **full general-purpose desktop distribution**: XFCE + Firefox + NetworkManager + apt + a user account + the agentic layer (a Linux distribution in the Ubuntu/Fedora sense; boots to the graphical desktop stack, verified — the desktop renders on real hardware / a GPU-backed VM, not a headless emulator).

It is a Linux *distribution* (Debian/Ubuntu-based), not a new kernel — "OS" in the sense Ubuntu/RHEL/Android are.

## How it differs from a normal Linux server

Same kernel and userland — the difference is that an **agent is infrastructure, not an afterthought**: a local model is a default service, the primary admin interface is natural language (CLI + web), the OS runs a **fleet of background agents** that do ops work and report to your enterprise channels, and it is tuned for **Arm CPU, GPU-free, offline**. It is an agentic *distribution/appliance*, honestly — the invention is the integration and the operating model, not a new kernel.

## Status & honest scope

A working system, not a finished product. The agent's guardrails are the `nsh` allow/deny classifier plus the audit log — a strong supervised-operator control, not yet a sandboxed policy engine (RBAC, seccomp, per-command dry-run). Connector integrations are real and work once credentials/webhooks are supplied. The OS boots as a standalone VM from a UEFI disk image (systemd-boot + its own kernel → the NightShift login shell — see [`image/`](image/README.md)) and also under `systemd-nspawn`; it is a Linux distribution, not a new kernel. Benchmarks and the Arm-kernel research behind the model choices live in the sister repo, [NightShift (llama-on-Arm)](https://github.com/fidel-makatia/NightShift-llama-on-Arm-CPUs). How that research maps into this OS — including **speculative decoding now wired into the live serving path** (measured 17.5 → 23.1 tok/s on Maverick, accuracy-free) — is documented honestly in [`INNOVATIONS.md`](INNOVATIONS.md).

## License

Apache-2.0.
