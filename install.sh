#!/usr/bin/env bash
# NightShift OS — one-command install of an on-prem, GPU-free agentic layer for Arm Linux.
# Turns any Arm64 Linux server into an AI-operated system: a local flagship-Llama server
# plus the `nsh` natural-language ops agent, managed by systemd.
#
#   sudo ./install.sh                      # flagship: Llama-4-Maverick Q4_0 (KleidiAI i8mm)
#   sudo ./install.sh --model qwen30b      # lighter/faster tier (30B MoE, 3B active)
#   sudo ./install.sh --model /path/to.gguf --threads 32
#
# Idempotent. No GPU. No data leaves the box.
set -euo pipefail

PREFIX=/opt/nightshift
MODELS=$PREFIX/models
THREADS=${THREADS:-$(( $(nproc) / 2 ))}   # one NUMA node is usually optimal for MoE
PORT=${PORT:-8080}
MODEL_ARG="maverick"
JOBS=$(nproc)

while [ $# -gt 0 ]; do case "$1" in
  --model) MODEL_ARG="$2"; shift 2;;
  --threads) THREADS="$2"; shift 2;;
  --port) PORT="$2"; shift 2;;
  *) echo "unknown arg: $1"; exit 1;;
esac; done

log(){ printf "\033[1;36m[nightshift]\033[0m %s\n" "$*"; }
[ "$(uname -m)" = "aarch64" ] || log "WARNING: not aarch64 — this appliance is tuned for Arm."
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }

log "1/5  dependencies"
if command -v apt-get >/dev/null; then
  apt-get update -qq && apt-get install -y -qq build-essential cmake curl git python3 \
    libcurl4-openssl-dev podman uidmap fuse-overlayfs >/dev/null
fi

log "2/5  build llama.cpp (KleidiAI i8mm for Arm Q4_0)"
mkdir -p "$PREFIX"
if [ ! -x "$PREFIX/llama.cpp/build/bin/llama-server" ]; then
  [ -d "$PREFIX/llama.cpp" ] || git clone --depth 1 https://github.com/ggml-org/llama.cpp "$PREFIX/llama.cpp"
  cmake -S "$PREFIX/llama.cpp" -B "$PREFIX/llama.cpp/build" \
        -DGGML_NATIVE=ON -DGGML_CPU_KLEIDIAI=ON -DLLAMA_CURL=ON -DCMAKE_BUILD_TYPE=Release >/dev/null
  cmake --build "$PREFIX/llama.cpp/build" -j "$JOBS" --target llama-server >/dev/null
fi
SERVER="$PREFIX/llama.cpp/build/bin/llama-server"

log "3/5  model"
mkdir -p "$MODELS"
case "$MODEL_ARG" in
  maverick)
    MODEL="$MODELS/Maverick-Q4_0/Llama-4-Maverick-17B-128E-Instruct-Q4_0-00001-of-00005.gguf"
    if [ ! -f "$MODEL" ]; then
      log "    downloading Llama-4-Maverick Q4_0 (~225 GB, flagship) ..."
      mkdir -p "$MODELS/Maverick-Q4_0"
      B="https://huggingface.co/unsloth/Llama-4-Maverick-17B-128E-Instruct-GGUF/resolve/main/Q4_0"
      for i in 00001 00002 00003 00004 00005; do
        f="Llama-4-Maverick-17B-128E-Instruct-Q4_0-${i}-of-00005.gguf"
        curl -L -C - -o "$MODELS/Maverick-Q4_0/$f" "$B/$f"
      done
    fi ;;
  qwen30b)
    MODEL="$MODELS/Qwen3-30B-A3B-Instruct-2507-UD-Q4_K_XL.gguf"
    [ -f "$MODEL" ] || curl -L -C - -o "$MODEL" \
      "https://huggingface.co/unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF/resolve/main/Qwen3-30B-A3B-Instruct-2507-UD-Q4_K_XL.gguf" ;;
  *) MODEL="$MODEL_ARG"; [ -f "$MODEL" ] || { echo "model not found: $MODEL"; exit 1; } ;;
esac

log "4/5  agents (CLI + web console + background runtime) and connectors"
D="$(dirname "$0")"
install -D -m 0755 "$D/nsh.py"                     /usr/local/bin/nsh
install -D -m 0755 "$D/nightshift-web.py"          /usr/local/bin/nightshift-web
install -D -m 0755 "$D/enterprise/nightshift-agentd.py" /usr/local/bin/nightshift-agentd
install -D -m 0644 "$D/enterprise/connectors.py"   /usr/local/lib/nightshift/connectors.py
install -D -m 0755 "$D/devops/nsdev"               /usr/local/bin/nsdev
install -D -m 0755 "$D/ci/nightshift-ci.py"        /usr/local/bin/nightshift-ci
install -D -m 0755 "$D/nightshift-term.py"         /usr/local/bin/nightshift-term
[ -f /etc/nightshift/ci.json ] || install -m 0644 "$D/ci/ci.example.json" /etc/nightshift/ci.json
# enterprise config (don't clobber existing)
install -d -m 0755 /etc/nightshift
[ -f /etc/nightshift/policy.json ]     || install -m 0644 "$D/policy/policy.example.json"          /etc/nightshift/policy.json
[ -f /etc/nightshift/agents.json ]     || install -m 0644 "$D/enterprise/agents.example.json"     /etc/nightshift/agents.json
[ -f /etc/nightshift/connectors.json ] || printf '{"console":{"type":"console"}}\n' > /etc/nightshift/connectors.json
[ -f /etc/nightshift/secrets.env ]     || { : > /etc/nightshift/secrets.env; chmod 600 /etc/nightshift/secrets.env; }

sed -e "s#@SERVER@#$SERVER#g" -e "s#@MODEL@#$MODEL#g" -e "s#@THREADS@#$THREADS#g" -e "s#@PORT@#$PORT#g" \
    "$D/systemd/nightshift-llm.service" > /etc/systemd/system/nightshift-llm.service
install -m 0644 "$D/systemd/nightshift-agentd.service" /etc/systemd/system/nightshift-agentd.service
install -m 0644 "$D/systemd/nightshift-ci.service"     /etc/systemd/system/nightshift-ci.service
install -m 0644 "$D/systemd/nightshift-term.service"   /etc/systemd/system/nightshift-term.service
cat > /etc/systemd/system/nightshift-web.service <<EOF
[Unit]
Description=NightShift OS web console
After=nightshift-llm.service
Wants=nightshift-llm.service
[Service]
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 /usr/local/bin/nightshift-web
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now nightshift-llm.service nightshift-web.service nightshift-agentd.service \
                       nightshift-ci.service nightshift-term.service

log "5/5  waiting for the model server to come up (first load streams weights from disk) ..."
for _ in $(seq 1 120); do
  [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/health" 2>/dev/null)" = "200" ] && break
  sleep 5
done

cat <<EOF

\033[1;32mNightShift OS is up.\033[0m  GPU-free · on-prem · Arm64.
  model server : http://127.0.0.1:$PORT   (systemd: nightshift-llm)
  ask it       : nsh "why is the root disk filling up?"
  web console  : http://<this-host>:8088  (systemd: nightshift-web)
  terminal     : http://<this-host>:8091  (agentic browser terminal — put behind auth)
  CI dashboard : http://<this-host>:8090  (webhook -> containerized build -> agent triage)
  containers   : nsdev shell | nsdev test  (rootless podman)
  background   : nightshift-agentd --list  (systemd: nightshift-agentd)
  connectors   : edit /etc/nightshift/connectors.json + /etc/nightshift/secrets.env (email/Teams/Slack)
  audit logs   : ~/.nightshift/audit.log , /var/log/nightshift-agentd.audit
EOF
