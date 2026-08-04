# How NightShift OS uses the NightShift research

NightShift OS is the productization of the research in the sister repos
([NightShift — Kimi/kernels](https://github.com/fidel-makatia/NightShift-a-trillion-parameter-AI-engineer-on-Arm-CPUs)
and [NightShift-llama-on-Arm](https://github.com/fidel-makatia/NightShift-llama-on-Arm-CPUs)).
This page maps each research result to how the OS actually uses it — honestly, including what
applies only to specific model tiers and what is still research.

## Status by innovation

| Research result | In the OS? | How / why |
|---|---|---|
| **Active-params set CPU speed** (17B-active ≈ 22 tok/s, faster than a 1T model) | ✅ **used — decision** | The flagship is **Llama-4-Maverick (17B active)**, chosen *because* active params — not total size — set CPU speed. |
| **KleidiAI Q4_0 i8mm on Arm** | ✅ **used — serving path** | The flagship is served as **Q4_0**, so the model server gets KleidiAI i8mm acceleration. (Upstream KleidiAI, selected deliberately.) |
| **RAM-resident beats streaming** (the WASTE head-to-head: 2.2 vs 0.29 tok/s on the same box) | ✅ **used — decision** | The model is held **fully resident in RAM**, never streamed from NVMe — directly the finding. |
| **Speculative decoding** (prompt-lookup, 1.66× accuracy-free on Kimi K2) | ✅ **used — wired into serving** | `nightshift-llm` runs with **`--spec-type ngram-simple`** (prompt-lookup): no draft model, vocab-agnostic, temp-0-identical output. **Measured on Maverick: 17.5 → 23.1 tok/s** on a code task (26% n-gram acceptance). Benefits every surface — CLI, web console, terminal, CI root-cause, background agents. |
| **iq1_s / VQ compute-wall** (i-quants decode ~27× slower than q4_K; the reason WASTE stays <1 tok/s) | ✅ **used — decision** | This is *why* the flagship avoids i-quants and uses **Q4_0** (i8mm-friendly) instead. |
| **Hand-written SMMLA Q2_K kernel** (1.41× over llama.cpp, bit-exact) | ⚙️ **tier-specific** | It accelerates the **Q2_K** GEMM path — it does **not** apply to the Q4_0 flagship (KleidiAI covers Q4_0). Available for a Q2_K model tier via the patched `libggml`; honest caveat: it's an isolated-GEMM win that did not move end-to-end at small scale. |
| **Kimi K3 (2.8T) on one Arm CPU** (first stable RAM-resident K3) | ⚙️ **available tier** | K3 can be served as a "max-capability" tier on a big-RAM host, but at ~2 tok/s it's too slow for interactive agent loops — so the **flagship is Maverick** for responsiveness. |
| **FGEQ** (frequency-graded expert quantization) | ⛔ **research / roadmap** | A feasibility simulation, not a shipped codec — **not used** in the OS. Would require a real GGUF variant + kernel dispatch. |

## Model tiers and which innovations apply

`install.sh --model <tier>` (or swapping the baked model) selects a tier; the innovations that apply differ:

| Tier | Quant | Speculative (ngram) | KleidiAI i8mm | SMMLA kernel | Notes |
|---|---|---|---|---|---|
| **Maverick (flagship)** | Q4_0 | ✅ | ✅ | — | best quality; ~17→23 tok/s with speculation |
| Qwen3-30B (fast) | Q4_K | ✅ | partial | — | snappy (44 tok/s class), great for interactive |
| Kimi K2 | Q2_K | ✅ | — | ✅ (patched libggml) | where the SMMLA kernel applies |
| Kimi K3 (max) | IQ1_S | ✅ | — | — | 2.8T, ~2 tok/s — capability, not speed |

## The honest bottom line

The OS **uses the applicable innovations**: the active-params/RAM-resident/compute-wall **findings**
drove the flagship design (Maverick Q4_0, resident, KleidiAI-accelerated), and **speculative decoding
is now wired into the live serving path** (measured speedup, accuracy-free). The **SMMLA kernel** and
**K3** apply to specific non-flagship tiers; **FGEQ** remains research. Nothing here is claimed as used
unless it actually runs in the OS.
