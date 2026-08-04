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
| **Hand-written SMMLA Q2_K kernel** (1.41× over llama.cpp, bit-exact) | ✅ **live in the Q2_K tier (proven)** | Wired into `libggml` and **running in a live Q2_K `llama-server`** (`nightshift-llm-q2k`, `:8081`, `LD_LIBRARY_PATH=/data/llama-q2k-lib`). When a Q2_K matmul runs, the server logs `[NightShift] SMMLA Q2_K kernel ACTIVE in inference path`. It accelerates the **Q2_K** GEMM only (the Q4_0 flagship uses KleidiAI instead). Honest caveats: it's a 1.41× isolated-GEMM win that didn't move end-to-end at 1.5B, and the demo model (1.5B-Q2_K) is low quality — the real Q2_K quality model is **Kimi K2 (1T)**. |
| **Kimi K3 (2.8T) on one Arm CPU** (first stable RAM-resident K3) | ⚙️ **available tier** | K3 can be served as a "max-capability" tier on a big-RAM host, but at ~2 tok/s it's too slow for interactive agent loops — so the **flagship is Maverick** for responsiveness. |
| **FGEQ** (frequency-graded expert quantization) | 🔬 **real codec + real kernel built & validated** (graph integration pending) | Upgraded from a simulation to (1) a **real codec** — on real Qwen3-30B experts, **~29% lower activation-weighted error at iso-footprint**; and (2) a **real mixed-precision MoE kernel** (`fgeq_kernel.c`) that dispatches a different bit-width per expert, **bit-exact vs fp32**, 128 tok/s. The last step to live serving is splicing the kernel into llama.cpp's `mul_mat_id` MoE op + a GGUF per-expert-bits extension. |

## Model tiers and which innovations apply

`install.sh --model <tier>` (or swapping the baked model) selects a tier; the innovations that apply differ:

| Tier | Quant | Speculative (ngram) | KleidiAI i8mm | SMMLA kernel | Notes |
|---|---|---|---|---|---|
| **Maverick (flagship)** | Q4_0 | ✅ | ✅ | — | best quality; ~17→23 tok/s with speculation |
| Qwen3-30B (fast) | Q4_K | ✅ | partial | — | snappy (44 tok/s class), great for interactive |
| Kimi K2 | Q2_K | ✅ | — | ✅ (patched libggml) | where the SMMLA kernel applies |
| Kimi K3 (max) | IQ1_S | ✅ | — | — | 2.8T, ~2 tok/s — capability, not speed |

## The honest bottom line

The OS **uses the applicable innovations, live**: the active-params/RAM-resident/compute-wall
**findings** drove the flagship design (Maverick Q4_0, resident, KleidiAI-accelerated);
**speculative decoding** is wired into the serving path (measured 17.5→23.1 tok/s, accuracy-free);
and the **hand-written SMMLA kernel** now runs in a live **Q2_K tier** (`:8081`, proven by the
server log). **K3** is an available max-capability tier; **FGEQ** is now a **real codec** (measured ~29% lower
activation-weighted error at iso-footprint on real weights) but is **not yet in the serving path**
(needs a per-expert mixed-precision ggml kernel). Nothing here is claimed as *used in serving* unless
it actually runs in the OS — verified on the Azure Cobalt 100 host.
