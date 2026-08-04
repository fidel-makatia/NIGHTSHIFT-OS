# NightShift OS for DevOps & software-engineering teams

NightShift OS ships as a container-capable host with DevOps-aware agents. It's built for the
servers engineering orgs already run on Arm (Graviton/Cobalt/Ampere): CI runners, build boxes,
staging hosts, internal tooling. The agents understand git, containers, Kubernetes, builds, and
IaC — and they run diagnostics on their own and report to where your team already works
(GitHub, Slack, Teams, email).

## Containers, baked in

A rootless, daemonless **Podman** runtime ships with the OS (Docker-CLI compatible; `docker`
works too if you prefer). Rootless-by-default means no privileged daemon socket to protect — the
right posture for an appliance.

### `nsdev` — ephemeral, reproducible dev/test containers
```bash
nsdev shell python:3.12-slim      # rootless shell, CWD mounted at /work
nsdev run node:22 npm ci          # run a command in a clean container
nsdev test                        # install deps + run the test suite in a clean container
nsdev build myapp:dev .           # build from a Dockerfile/Containerfile
nsdev ps | images | clean
```
Or let the agent drive it:
```
nsh "run the test suite in a clean python container and summarize any failures"
```

## DevOps-aware agents

The agents' safe-command classifier understands DevOps tooling. Read-only inspection runs
automatically; anything that changes state is gated (approval in `nsh`/web; recommended-only for
background jobs).

| Tool | Auto-runs (read) | Gated (mutate) |
|---|---|---|
| git | `status log diff show branch remote ls-files blame shortlog` | `commit push merge reset clean` |
| podman / docker | `ps images logs inspect stats top history` | `run build rm rmi prune` |
| kubectl | `get describe logs top explain` | `apply delete scale rollout` |
| helm | `list status get history` | `install upgrade uninstall` |
| terraform | `plan show validate output state` | `apply destroy` |
| npm / pip / cargo / go | `list outdated audit freeze tree` | `install publish` |

So an engineer (or a background job) can safely ask *"which containers are unhealthy and why?"* or
*"what changed in this repo since the last tag?"* and the agent just does it; a deploy or a
`kubectl apply` still needs a human `y`.

## Background DevOps agents

Configured in `enterprise/agents.example.json`, delivered via the connectors:

| Job | Schedule | What it does |
|---|---|---|
| `container-health-watch` | every 5 min | flags exited/looping/unhealthy containers, tails their logs → Teams |
| `image-disk-audit` | daily | image/volume disk usage + dangling images, recommends prune → email |
| `deploy-endpoints-watch` | every 5 min | verifies each exposed service's local health endpoint → Teams |
| `ci-failure-triage` | every 15 min | scans recent CI logs + failed build units, root-causes failures → Slack + **GitHub issue** |

## GitHub connector

The `github` connector files an agent's report as a GitHub issue — so CI triage and ops findings
land in the repo your engineers already watch:
```json
"ci-github": {"type": "github", "repo": "acme/platform", "token": "$ENV:NS_GITHUB_TOKEN",
              "labels": ["nightshift", "ops"]}
```
(The sister repo also ships a [PR-review GitHub Action](https://github.com/fidel-makatia/NightShift-a-trillion-parameter-AI-engineer-on-Arm-CPUs) that runs the same local models — an on-prem reviewer with no code leaving your infra.)

## Why an engineering org wants this

- **On-prem, no egress.** Source, logs, and prompts never leave the box — usable in regulated and
  air-gapped build environments where SaaS DevOps assistants can't go.
- **On the CPUs you already have.** Runs on the Arm fleet you bought for CI/compute; no GPU line item.
- **Agents do the toil.** Health reports, container triage, CI root-causing, log triage — filed to
  GitHub/Slack/Teams while your engineers sleep.

## Honest scope

Container runtime and the DevOps command awareness are real and shipped. `nsdev` is a thin,
practical wrapper over podman/docker. The background DevOps jobs run read-only and *report/recommend*;
closed-loop actions (deploys, prunes, `kubectl apply`) are opt-in (`mode: auto`) and still
deny-list-bounded. A full CI system (git-webhook → build → gate) is a natural next module, not yet
included — today NightShift *triages and reports on* CI rather than *being* the CI.
