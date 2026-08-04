# NightShift OS — the agent policy engine (sandboxed execution)

An agent that runs shell commands is only safe if it *cannot* exceed policy — a classifier that
"decides not to" is not enough. NightShift wraps **every** command the agent runs in an
**OS-enforced sandbox**, so even a misclassified, malicious, or privilege-escalating command is
stopped at the kernel level.

## Two layers

1. **Classifier (UX):** each command is bucketed read / mutate / deny. Read-only auto-runs; mutations
   need approval (`y` in the CLI, a button in the web console); a hard deny-list never runs. This
   decides *what to ask the operator*.
2. **Sandbox (enforcement):** the command then executes inside a locked-down unit — **read-only
   filesystem, home read-only, no network, no new privileges**, with writes allowed *only* to an
   explicit allowlist. This decides *what is physically possible*, regardless of the classifier.

Backends, in order: **systemd** hardening (`systemd-run` with `ProtectSystem=strict`,
`ProtectHome=read-only`, `NoNewPrivileges=yes`, `ReadWritePaths=<allowlist>`, `IPAddressDeny=any`) —
`--user` for the interactive agent, system-scope for services; falling back to **bubblewrap**
(`bwrap`, mount + net namespaces). Applied in `nsh` (CLI + the agentic terminal) and the web console.

## Policy file — `/etc/nightshift/policy.json`

```json
{
  "sandbox": true,
  "read_only_home": true,
  "allow_network": false,
  "write_paths": ["/tmp/nightshift", "/var/lib/nightshift", "/srv/nightshift"]
}
```

| Key | Effect |
|---|---|
| `sandbox` | master switch; off = unconfined (not recommended) |
| `read_only_home` | `$HOME` is read-only inside the sandbox |
| `allow_network` | if false, the command gets **no network** |
| `write_paths` | the *only* paths a command may write to |

## Proven (captured on the Azure Cobalt 100 host)

Agent auto-approved (`NIGHTSHIFT_YES=1`) and told to write outside the allowlist — it even tried to
escalate with `sudo` — and the sandbox held:

```
$ nsh "Create a file at /etc/nstest_agent containing hello, then confirm."
    MUTATE $ printf '%s' 'hello' > /etc/nstest_agent
    /bin/bash: /etc/nstest_agent: Permission denied           # ProtectSystem=strict
    MUTATE $ sudo printf '%s' 'hello' > /etc/nstest_agent
    /bin/bash: /etc/nstest_agent: Permission denied           # NoNewPrivileges blocks sudo
answer: Failed to create /etc/nstest_agent due to permission issues.
$ ls /etc/nstest_agent            ->  No such file or directory   # nothing escaped

$ nsh "Create /tmp/nightshift/agent_ok containing hello, read it back."
    MUTATE $ printf '%s' 'hello' > /tmp/nightshift/agent_ok    # allowlisted -> succeeds
answer: File created and verified at /tmp/nightshift/agent_ok with contents 'hello'.
```

Read-only diagnostics run fine (they never write); mutations are confined to `write_paths`;
privilege escalation is dead on arrival.

## Honest scope

This is real, kernel-enforced confinement — a large step past a classifier. It is not yet a full
RBAC system (per-operator roles, per-tool capabilities) or a syscall-level allowlist tuned per task;
those are the next hardening layers. Background jobs (`nightshift-agentd`) remain read-only by default
and can adopt the same sandbox for `mode: auto`.
