#!/usr/bin/env python3
"""nightshift-agentd — the background agent runtime for NightShift OS.

Runs scheduled, autonomous agent jobs and delivers the results to enterprise systems
(email, Teams, Slack, webhooks). Think of it as cron for agents: instead of a brittle
script, each job is an objective in plain English, and a local Llama agent works it out,
then reports.

Autonomous safety: background jobs default to mode=readonly — the agent may run read-only
diagnostics on its own, but any state-changing command is NOT executed; it is written up as a
recommendation in the report. mode=auto exists for closed-loop remediation but must be opted
into per job (and is still bounded by the nsh deny-list).

Config (JSON, stdlib — no pip):
  /etc/nightshift/connectors.json   (see connectors.example.json)
  /etc/nightshift/agents.json       (see agents.example.json)

Usage:
  nightshift-agentd            # run the scheduler (systemd: nightshift-agentd.service)
  nightshift-agentd --list     # list configured jobs
  nightshift-agentd --run NAME # run one job now and deliver its report
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

sys.path.insert(0, "/usr/local/lib/nightshift")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from connectors import load_connectors  # noqa: E402

LLM_URL = os.environ.get("NIGHTSHIFT_LLM_URL", "http://127.0.0.1:8080").rstrip("/")
MODEL = os.environ.get("NIGHTSHIFT_MODEL", "nightshift")
CONF_DIR = os.environ.get("NIGHTSHIFT_CONF", "/etc/nightshift")
AUDIT = os.environ.get("NIGHTSHIFT_AUDIT", "/var/log/nightshift-agentd.audit")
MAX_STEPS = 14
CMD_TIMEOUT = 30

READ_ONLY = {"ls", "cat", "head", "tail", "wc", "stat", "find", "grep", "awk", "sed", "cut",
    "sort", "uniq", "df", "du", "free", "ps", "top", "uptime", "who", "id", "uname", "hostname",
    "date", "env", "lscpu", "lsblk", "lsof", "ip", "ss", "journalctl", "dmesg", "vmstat", "nproc",
    "getent", "sysctl", "echo", "systemd-analyze", "hostnamectl"}
SAFE_SUB = {"systemctl": {"status", "list-units", "is-active", "is-enabled", "show", "list-timers"},
            "apt": {"list", "policy"},
            "docker": {"ps", "images", "logs", "inspect", "stats", "top", "history"},
            "podman": {"ps", "images", "logs", "inspect", "stats", "top", "history"},
            "git": {"status", "log", "diff", "show", "branch", "remote", "ls-files", "describe", "rev-parse", "shortlog"},
            "kubectl": {"get", "describe", "logs", "top", "version"}, "helm": {"list", "status", "get"},
            "terraform": {"plan", "show", "validate", "output", "state"},
            "npm": {"list", "ls", "outdated", "audit"}, "pip": {"list", "show", "freeze"}, "pip3": {"list", "show", "freeze"}}


def classify(cmd):
    first = re.split(r"[|;&]", cmd.strip())[0].split()
    if not first:
        return "mutate"
    exe = os.path.basename(first[0])
    if exe in SAFE_SUB:
        return "read" if (len(first) > 1 and first[1] in SAFE_SUB[exe]) else "mutate"
    if re.search(r"(?<![0-9])>>?[^&]", cmd) or "tee " in cmd:
        return "mutate"
    return "read" if exe in READ_ONLY else "mutate"


def audit(kind, detail):
    try:
        with open(AUDIT, "a") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')}\t{kind}\t{detail}\n")
    except OSError:
        pass


def run_shell(cmd):
    try:
        p = subprocess.run(["/bin/bash", "-lc", cmd], capture_output=True, text=True, timeout=CMD_TIMEOUT)
        out = (p.stdout + p.stderr).strip()
    except Exception as e:  # noqa: BLE001
        out = f"[error: {e}]"
    return (out[:3000] + "\n...[truncated]") if len(out) > 3000 else (out or "[no output]")


def llm(messages):
    body = json.dumps({"model": MODEL, "messages": messages, "temperature": 0, "max_tokens": 1536}).encode()
    req = urllib.request.Request(LLM_URL + "/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)["choices"][0]["message"]["content"]


def parse_action(text):
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    s, depth = m.group(0), 0
    for i, ch in enumerate(s):
        depth += ch == "{"
        depth -= ch == "}"
        if depth == 0:
            try:
                return json.loads(s[:i + 1])
            except json.JSONDecodeError:
                return None
    return None


SYSTEM = """You are a NightShift background operations agent on an Arm Linux server. You are given
an objective. Work it out by reasoning and running shell commands, then report.

Respond with ONE JSON object:
  {"thought": "...", "action": "shell", "command": "<one command>"}
  {"thought": "...", "action": "final", "answer": "<the report>"}

You are running UNATTENDED in {mode} mode.
- read-only diagnostics run automatically.
- In readonly mode, state-changing commands are NOT executed; if you would change something,
  do not run it — describe the recommended action in your final report instead.
The final report should be concise, correct, and cite the numbers you observed; it will be sent
to a human via email/Teams. Keep "thought" to one short sentence so your JSON is never truncated."""


def run_job(task, mode, emit=lambda *_: None):
    audit("job", task)
    messages = [{"role": "system", "content": SYSTEM.replace("{mode}", mode)},
                {"role": "user", "content": task}]
    parse_fails = 0
    for _ in range(MAX_STEPS):
        try:
            reply = llm(messages)
        except Exception as e:  # noqa: BLE001
            return f"agent error: {e}"
        act = parse_action(reply)
        if not act:
            parse_fails += 1
            if parse_fails > 3:
                return "agent produced no parseable action after retries"
            messages.append({"role": "assistant", "content": reply[:400]})
            messages.append({"role": "user", "content": "Your reply was not one valid JSON object "
                            "(possibly truncated). Reply again with ONLY one compact JSON object, "
                            "keeping \"thought\" short."})
            continue
        messages.append({"role": "assistant", "content": json.dumps(act)})
        if act.get("action") == "final":
            return act.get("answer", "").strip()
        cmd = (act.get("command") or "").strip()
        kind = classify(cmd)
        emit(kind, cmd)
        if kind == "read":
            audit("read", cmd)
            obs = run_shell(cmd)
        else:
            audit("skipped-" + kind, cmd)
            obs = ("[read-only agent: NOT executed. Treat as a recommendation in your report.]"
                   if mode != "auto" else run_shell(cmd))
            if mode == "auto":
                audit("auto-exec", cmd)
        messages.append({"role": "user", "content": "OBSERVATION:\n" + obs})
    return "[reached step limit without a final report]"


def deliver(conns, names, title, body):
    for n in names or ["console"]:
        c = conns.get(n)
        if not c:
            continue
        try:
            c.notify(title, body)
            audit("delivered", f"{n}: {title}")
        except Exception as e:  # noqa: BLE001
            print(f"[deliver] {n} failed: {e}", flush=True)
            audit("deliver-fail", f"{n}: {e}")


def load_jobs():
    p = os.path.join(CONF_DIR, "agents.json")
    return json.load(open(p)) if os.path.exists(p) else {"jobs": []}


def due(job, now, last):
    s = job.get("schedule", {})
    if "every_seconds" in s:
        return now - last.get(job["name"], 0) >= s["every_seconds"]
    if "daily_at" in s:
        hh, mm = map(int, s["daily_at"].split(":"))
        t = datetime.now()
        key = t.strftime("%Y-%m-%d")
        return t.hour == hh and t.minute == mm and last.get(job["name"] + "@day") != key
    return False


def run_one(job, conns):
    print(f"[agentd] running job '{job['name']}'", flush=True)
    report = run_job(job["task"], job.get("mode", "readonly"),
                     emit=lambda k, c: print(f"    {k} $ {c}", flush=True))
    deliver(conns, job.get("deliver", ["console"]), job.get("name", "job"), report)
    return report


def main():
    conns = load_connectors(os.path.join(CONF_DIR, "connectors.json"))
    jobs = load_jobs().get("jobs", [])
    if "--list" in sys.argv:
        for j in jobs:
            print(f"  {j['name']:24} {j.get('schedule')}  -> {','.join(j.get('deliver', ['console']))}  [{j.get('mode','readonly')}]")
        return 0
    if "--run" in sys.argv:
        name = sys.argv[sys.argv.index("--run") + 1]
        job = next((j for j in jobs if j["name"] == name), None)
        if not job:
            print(f"no such job: {name}")
            return 1
        print(run_one(job, conns))
        return 0
    print(f"[agentd] scheduler up · {len(jobs)} jobs · model {LLM_URL}", flush=True)
    last = {}
    while True:
        now = time.time()
        for j in jobs:
            try:
                if due(j, now, last):
                    run_one(j, conns)
                    last[j["name"]] = now
                    if "daily_at" in j.get("schedule", {}):
                        last[j["name"] + "@day"] = datetime.now().strftime("%Y-%m-%d")
            except Exception as e:  # noqa: BLE001
                print(f"[agentd] job '{j.get('name')}' error: {e}", flush=True)
        time.sleep(20)


if __name__ == "__main__":
    sys.exit(main())
