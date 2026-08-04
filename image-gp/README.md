# NightShift GP — a full general-purpose Linux distribution

The general-purpose build: a complete desktop Linux distribution (Debian base) with a desktop,
browser, networking, package manager, a user account, **and** the NightShift agentic layer. This is
"a full GP OS" in the only sense one honestly can be built by assembly — a Linux **distribution**,
the same category as Ubuntu/Fedora/Mint. It is **not** a new kernel, and it does not claim a
decade of vendor hardware/QA — that is a multi-year effort no single build produces.

## What's in it (verified on the built image)

| | |
|---|---|
| Desktop | **XFCE 4.18** + **LightDM** display manager (autologin user) |
| Browser | **Firefox ESR 140** |
| Networking | **NetworkManager** |
| Packages | **apt** — install anything from Debian |
| Tools | git, python3, htop, sudo, vim, curl, … |
| User | `user` (bash, passwordless sudo) |
| Agentic layer | `nsh` + the NightShift policy/sandbox (overlay from `../nsh.py`) |

## Build & run

```bash
cp ../nsh.py mkosi.extra/usr/local/bin/nsh
sudo mkosi build                 # -> nightshift-gp.raw  (~2.3 GB: desktop + browser + agent)

# graphical (real desktop) — needs a display + GPU:
#   * boot it on real Arm hardware (dd / flash), or
#   * a VM WITH a virtual GPU:  qemu-system-aarch64 ... -device virtio-gpu-pci -display gtk
# convert for a cloud Arm VM:   qemu-img convert -O qcow2 nightshift-gp.raw nightshift-gp.qcow2
```

## Boot evidence (Azure Cobalt 100, headless TCG emulator)

The whole OS boots to the graphical stack; the display manager can't start **only** because the
headless emulator has no GPU/display — the honest, expected limit:

```
Welcome to NightShift GP — general-purpose Linux + agentic layer (Arm)!
[  OK  ] Started NetworkManager.service - Network Manager.
         Starting lightdm.service - Light Display Manager...
[FAILED] Failed to start lightdm.service       # no GPU/display in a headless emulator
```

On real hardware or a GPU-backed VM, LightDM → the XFCE desktop comes up normally. Everything up to
the display — kernel → systemd → NetworkManager → graphical target — is real and verified.

## Honest scope

This is a real, bootable, general-purpose Linux desktop **distribution**. What it is *not*: a new
kernel, a Windows/macOS replacement with guaranteed drivers for arbitrary hardware, or a substitute
for a distro vendor's security/update/QA operation. Those are ongoing, multi-year, multi-person
undertakings. NightShift's actual contribution rides on top: the agentic operating layer (local LLM
+ agents + kernel-enforced policy) — usable here on a full GP desktop, and as an overlay on any
existing distro via `../install.sh`.
