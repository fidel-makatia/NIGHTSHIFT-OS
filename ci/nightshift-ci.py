#!/usr/bin/env python3
"""nightshift-ci — on-prem, container-native CI baked into NightShift OS.

A git webhook lands here; NightShift clones the commit, runs the build/test in a clean rootless
Podman container, and — when it fails — a local agent root-causes the log and files the report to
GitHub / Slack / Teams. A small status page shows recent runs. No cloud CI, no code leaving the box.

stdlib only. Requires: git, podman (or docker), and the NightShift connectors.

Config /etc/nightshift/ci.json:
  {
    "listen": 8090,
    "secret": "$ENV:NS_CI_SECRET",             # optional GitHub webhook secret (HMAC-SHA256)
    "workdir": "/var/lib/nightshift-ci",
    "default": {"image": "docker.io/library/python:3.12-slim",
                "test": "pip install -q -r requirements.txt 2>/dev/null; pytest -q",
                "deliver": ["console"]},
    "repos": {
      "acme/platform": {"image": "docker.io/library/node:22",
                        "test": "npm ci && npm test", "branches": ["main"],
                        "deliver": ["ci-github", "ops-slack"]}
    }
  }
"""
import hashlib
import hmac
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, "/usr/local/lib/nightshift")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "enterprise"))
try:
    from connectors import load_connectors
except Exception:  # noqa: BLE001
    def load_connectors(_):
        class C:
            def notify(self, t, b): print(f"[ci/console] {t}\n{b}", flush=True); return True
        return {"console": C()}

LLM_URL = os.environ.get("NIGHTSHIFT_LLM_URL", "http://127.0.0.1:8080").rstrip("/")
MODEL = os.environ.get("NIGHTSHIFT_MODEL", "nightshift")
CONF = os.environ.get("NIGHTSHIFT_CI_CONF", "/etc/nightshift/ci.json")
RT = subprocess.run(["bash", "-lc", "command -v podman || command -v docker"],
                    capture_output=True, text=True).stdout.strip() or "podman"

CFG = {}
CONNS = {}
RUNS = []          # newest first: {id, repo, ref, sha, status, started, secs, log}
Q = queue.Queue()
LOCK = threading.Lock()


def load():
    global CFG, CONNS
    CFG = json.load(open(CONF)) if os.path.exists(CONF) else {
        "listen": 8090, "workdir": "/tmp/nightshift-ci",
        "default": {"image": "docker.io/library/python:3.12-slim",
                    "test": "pip install -q -r requirements.txt 2>/dev/null; pytest -q || true",
                    "deliver": ["console"]}, "repos": {}}
    cpath = os.path.join(os.path.dirname(CONF), "connectors.json")
    CONNS = load_connectors(cpath)


def repo_cfg(full_name):
    c = dict(CFG.get("default", {}))
    c.update(CFG.get("repos", {}).get(full_name, {}))
    return c


def llm_rootcause(repo, sha, log_tail):
    """Ask the local model to root-cause a CI failure from the log tail."""
    try:
        body = json.dumps({"model": MODEL, "temperature": 0, "max_tokens": 300, "messages": [
            {"role": "system", "content": "You are a CI assistant. Given the tail of a failed "
             "build/test log, state the most likely root cause in 1-3 sentences and the single most "
             "useful next step. Be concrete."},
            {"role": "user", "content": f"Repo {repo} @ {sha[:8]} failed. Log tail:\n{log_tail[-3000:]}"}]}).encode()
        req = urllib.request.Request(LLM_URL + "/v1/chat/completions", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.load(r)["choices"][0]["message"]["content"].strip()
    except Exception as e:  # noqa: BLE001
        return f"(root-cause unavailable: {e})"


def run_build(job):
    rid = job["id"]
    wd = os.path.join(CFG.get("workdir", "/tmp/nightshift-ci"), rid)
    os.makedirs(wd, exist_ok=True)
    logf = os.path.join(wd, "build.log")
    c = repo_cfg(job["repo"])
    branch = job.get("ref", "").split("/")[-1] or "main"
    t0 = time.time()

    def sh(cmd, timeout=1800):
        p = subprocess.run(["bash", "-lc", cmd], capture_output=True, text=True, timeout=timeout, cwd=wd)
        with open(logf, "a") as f:
            f.write(f"$ {cmd}\n{p.stdout}{p.stderr}\n")
        return p.returncode, p.stdout + p.stderr

    try:
        with open(logf, "w") as f:
            f.write(f"# NightShift CI · {job['repo']} @ {job['sha'][:8]} · branch {branch}\n\n")
        rc, _ = sh(f"rm -rf src && git clone --depth 1 --branch {branch} {job['url']} src")
        if rc != 0:
            rc, _ = sh(f"rm -rf src && git clone --depth 1 {job['url']} src")   # fallback: default branch
        image, test = c.get("image"), c.get("test")
        rc, out = sh(f'{RT} run --rm -v "{wd}/src":/src -w /src {image} bash -lc {json.dumps(test)}')
        status = "PASS" if rc == 0 else "FAIL"
    except subprocess.TimeoutExpired:
        status, out = "TIMEOUT", "[build exceeded time limit]"
    except Exception as e:  # noqa: BLE001
        status, out = "ERROR", str(e)
    secs = round(time.time() - t0, 1)

    tail = open(logf).read()[-3500:] if os.path.exists(logf) else out
    summary = f"CI {status} · {job['repo']} @ {job['sha'][:8]} · {secs}s"
    body = summary
    if status != "PASS":
        rc_note = llm_rootcause(job["repo"], job["sha"], tail)
        body += f"\n\nRoot cause (agent):\n{rc_note}\n\n--- log tail ---\n{tail[-1500:]}"
    with LOCK:
        RUNS.insert(0, {"id": rid, "repo": job["repo"], "ref": branch, "sha": job["sha"][:8],
                        "status": status, "started": job["started"], "secs": secs})
        del RUNS[50:]
    for n in c.get("deliver", ["console"]):
        conn = CONNS.get(n)
        if conn:
            try:
                conn.notify(summary, body)
            except Exception as e:  # noqa: BLE001
                print(f"[ci] deliver {n} failed: {e}", flush=True)
    print(f"[ci] {summary}", flush=True)


def worker():
    while True:
        run_build(Q.get())


def enqueue(repo, url, ref, sha):
    rid = f"{repo.replace('/', '_')}-{sha[:8]}-{int(time.time())}"
    Q.put({"id": rid, "repo": repo, "url": url, "ref": ref, "sha": sha,
           "started": datetime.now().isoformat(timespec="seconds")})
    return rid


PAGE = """<!doctype html><meta charset=utf-8><title>NightShift CI</title>
<style>body{{background:#0d0e10;color:#dee0e4;font:14px -apple-system,Segoe UI,sans-serif;margin:0}}
h1{{padding:16px 20px;margin:0;border-bottom:1px solid #23262c;font-size:18px}}h1 b{{color:#e87846}}
table{{width:100%;border-collapse:collapse}}td,th{{text-align:left;padding:10px 20px;border-bottom:1px solid #191b1f}}
.PASS{{color:#5ed682}}.FAIL,.ERROR,.TIMEOUT{{color:#e05a5a}}a{{color:#56b6e0}}.dim{{color:#8a8f98}}</style>
<h1>NIGHT<b>SHIFT</b> CI <span class=dim style="font-size:13px">· on-prem · container-native · {rt}</span></h1>
<table><tr><th>status</th><th>repo</th><th>branch</th><th>commit</th><th>started</th><th>secs</th><th>log</th></tr>
{rows}</table>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _s(self, code, ctype, body):
        self.send_response(code); self.send_header("Content-Type", ctype); self.end_headers()
        self.wfile.write(body if isinstance(body, bytes) else body.encode())

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/index"):
            with LOCK:
                rows = "".join(
                    f"<tr><td class={r['status']}>{r['status']}</td><td>{r['repo']}</td><td>{r['ref']}</td>"
                    f"<td>{r['sha']}</td><td class=dim>{r['started']}</td><td>{r['secs']}</td>"
                    f"<td><a href='/runs/{r['id']}'>log</a></td></tr>" for r in RUNS) or \
                    "<tr><td colspan=7 class=dim>no runs yet — push to a configured repo, or POST /trigger</td></tr>"
            return self._s(200, "text/html; charset=utf-8", PAGE.format(rt=os.path.basename(RT), rows=rows))
        m = re.match(r"/runs/([\w.-]+)$", self.path)
        if m:
            p = os.path.join(CFG.get("workdir", "/tmp/nightshift-ci"), m.group(1), "build.log")
            return self._s(200, "text/plain; charset=utf-8", open(p).read() if os.path.exists(p) else "no such run")
        self._s(404, "text/plain", "not found")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n)
        # optional HMAC verification for GitHub webhooks
        secret = CFG.get("secret", "")
        if secret and secret.startswith("$ENV:"):
            secret = os.environ.get(secret[5:], "")
        if self.path == "/hook":
            if secret:
                sig = self.headers.get("X-Hub-Signature-256", "")
                good = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
                if not hmac.compare_digest(sig, good):
                    return self._s(401, "text/plain", "bad signature")
            d = json.loads(raw or b"{}")
            repo = d.get("repository", {}).get("full_name", "unknown")
            url = d.get("repository", {}).get("clone_url", "")
            ref = d.get("ref", "refs/heads/main")
            sha = d.get("after") or d.get("head_commit", {}).get("id", "0" * 40)
            branch = ref.split("/")[-1]
            allowed = repo_cfg(repo).get("branches")
            if allowed and branch not in allowed:
                return self._s(200, "application/json", b'{"skipped":"branch not tracked"}')
            rid = enqueue(repo, url, ref, sha)
            return self._s(202, "application/json", json.dumps({"queued": rid}).encode())
        if self.path == "/trigger":   # manual trigger for testing: {"url":..,"repo":..,"ref":..,"sha":..}
            d = json.loads(raw or b"{}")
            rid = enqueue(d.get("repo", "manual/trigger"), d["url"],
                          d.get("ref", "refs/heads/main"), d.get("sha", "manual00"))
            return self._s(202, "application/json", json.dumps({"queued": rid}).encode())
        self._s(404, "text/plain", "not found")


def main():
    load()
    os.makedirs(CFG.get("workdir", "/tmp/nightshift-ci"), exist_ok=True)
    for _ in range(2):
        threading.Thread(target=worker, daemon=True).start()
    port = int(CFG.get("listen", 8090))
    print(f"nightshift-ci on :{port} · runtime {RT} · {len(CFG.get('repos', {}))} tracked repos", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()


if __name__ == "__main__":
    main()
