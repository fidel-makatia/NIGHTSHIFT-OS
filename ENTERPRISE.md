# NightShift OS — the enterprise agent layer

Background agents that do ops work on a schedule and report to your enterprise channels. This is
the part that makes NightShift OS an operating layer, not just a chat prompt: **agents run
unattended and reach email, Microsoft Teams, and Slack.**

## Model

```
  /etc/nightshift/agents.json        (jobs: objective + schedule + delivery + mode)
  /etc/nightshift/connectors.json    (how to reach email / Teams / Slack / webhooks)
  /etc/nightshift/secrets.env        (root-only 0600 — SMTP/webhook secrets)
          │
          ▼
  nightshift-agentd  ──ReAct──▶ local Llama (127.0.0.1:8080)
     (systemd service)           runs read-only diagnostics, writes a report
          │
          ▼   deliver()
  connectors ──▶ email (SMTP) · Teams (webhook) · Slack (webhook) · ITSM (webhook)
```

`nightshift-agentd` is **cron for agents**. A job is an objective in plain English; the agent
figures out the commands, runs the read-only ones itself, and produces a report that is delivered
through the connectors you list.

## Defining a job — `agents.json`

```json
{ "jobs": [
  { "name": "morning-health-report",
    "schedule": {"daily_at": "07:00"},
    "task": "Produce a morning health report: disk per mount, memory/swap, load, failed units, top 3 processes by memory. Flag anything that needs attention.",
    "deliver": ["ops-email", "ops-teams"],
    "mode": "readonly" },

  { "name": "failed-units-watch",
    "schedule": {"every_seconds": 300},
    "task": "List any systemd units in the failed state. If none, reply 'OK: no failed units'; otherwise summarize each unit's recent journal.",
    "deliver": ["ops-teams"],
    "mode": "readonly" }
]}
```

| Field | Meaning |
|---|---|
| `schedule` | `{"every_seconds": N}` or `{"daily_at": "HH:MM"}` |
| `task` | the objective, in plain English |
| `deliver` | connector names to send the report to |
| `mode` | `readonly` (default — investigate & recommend) or `auto` (execute remediation, deny-list still applies) |

Manage jobs:
```bash
nightshift-agentd --list
nightshift-agentd --run morning-health-report   # run once now, deliver the report
systemctl status nightshift-agentd              # the scheduler
```

## Connectors — `connectors.json`

```json
{
  "ops-email": {"type": "email", "host": "smtp.office365.com", "port": 587,
                "user": "nightshift@acme.com", "password": "$ENV:NS_SMTP_PASS",
                "from": "nightshift@acme.com", "to": ["sre@acme.com"],
                "imap_host": "outlook.office365.com"},
  "ops-teams": {"type": "teams", "webhook": "$ENV:NS_TEAMS_WEBHOOK"},
  "ops-slack": {"type": "slack", "webhook": "$ENV:NS_SLACK_WEBHOOK"},
  "itsm":      {"type": "webhook", "url": "$ENV:NS_ITSM_WEBHOOK"}
}
```

| Type | Transport | Setup |
|---|---|---|
| `email` | SMTP send (STARTTLS) + IMAP read | mailbox creds; `read_inbox()` lets triage agents act on mail |
| `teams` | Microsoft Teams **Incoming Webhook** (MessageCard) | paste the channel's webhook URL |
| `slack` | Slack **Incoming Webhook** | paste the webhook URL |
| `webhook` | generic JSON POST | wire into PagerDuty / ServiceNow / n8n / etc. |
| `console` | stdout | for testing without any external system |

**Secrets** use `"$ENV:VAR"` and are resolved from the environment — put them in
`/etc/nightshift/secrets.env` (root-only, `0600`, loaded by the service's `EnvironmentFile`), never
in the JSON.

## Safety model for autonomous agents

Unattended autonomy is the risky part, so it is constrained:

- **`readonly` (default):** the agent runs only read-only diagnostics automatically. Anything that
  would change state is **not executed** — it is written into the report as a recommended action.
- **`auto` (opt-in per job):** enables closed-loop remediation, still bounded by the same hard
  deny-list (`rm -rf /`, `mkfs`, `dd of=/dev/…`, `reboot`, fork-bombs, …).
- **Every** command, decision, and delivery is timestamped to `/var/log/nightshift-agentd.audit`.

## Proven

Ran live on an Azure Cobalt 100 VM: `nightshift-agentd --run failed-units-watch` executed a
read-only `systemctl list-units --failed`, produced a report, and delivered it through a connector.
Email/Teams/Slack are the same `notify()` call with real SMTP/webhook code behind them.

## What a production rollout would add

- A sandboxed policy engine (RBAC per operator, seccomp, per-command dry-run) in place of the
  allow/deny classifier.
- Structured tools (typed `service_action`, `read_file`) instead of raw shell.
- Fleet mode: one control plane fanning objectives to many servers, each running its own local model.
