# NightShift OS — bootable UEFI disk image

Builds NightShift OS as a **standalone-bootable disk image**: a GPT disk with an EFI System
Partition, **systemd-boot**, and its **own kernel** — the thing you flash to a machine or boot as a
VM, not just an `nspawn` container. Built with [`mkosi`](https://github.com/systemd/mkosi).

```bash
sudo mkosi build     # -> nightshift-os.raw  (GPT + ESP + systemd-boot + kernel + NightShift identity)
sudo mkosi qemu      # boot it in QEMU under UEFI (AAVMF) firmware
```

The image carries the NightShift identity (`/etc/os-release`, MOTD, hostname `nightshift`), the
`nsh` agent, and a boot banner service. For a full production image, overlay the model + llama.cpp
runtime from [`../distro`](../distro) (Ubuntu-noble base for glibc compatibility) via `mkosi.extra`.

## Proven: it boots as a standalone VM (UEFI → bootloader → kernel → NightShift OS)

Built on the Azure Cobalt 100 host and booted in QEMU (aarch64, AAVMF UEFI firmware, TCG — no
nested KVM, so emulation is slow but real). Captured console:

```
BdsDxe: loading Boot0001 "UEFI QEMU QEMU HARDDISK"          # UEFI firmware loads the ESP bootloader
EFI stub: Booting Linux Kernel...                           # systemd-boot -> kernel via EFI
Linux version 6.1.0-52-arm64 ... Debian 6.1.180-1           # its own kernel
systemd[1]: Detected virtualization qemu ... architecture arm64
systemd[1]: Hostname set to <nightshift>                    # systemd as PID 1
...
Welcome to NightShift OS 0.1 (agentic · Arm · GPU-free)!
[  OK  ] Finished nightshift-welcome - NightShift OS welcome banner.
Debian GNU/Linux 12 nightshift ttyAMA0
nightshift login: root (automatic login)

  N I G H T S H I F T   O S   ·  agentic · Arm · GPU-free
  A local Llama runs this machine. Talk to it:  nsh "<what you want done>"
  Web console :8088   ·   agentic terminal :8091   ·   CI :8090
root@nightshift:~#
```

That is a genuine bare-metal-style boot: UEFI firmware → systemd-boot off the image's ESP → the
image's own kernel → `systemd` as PID 1 → multi-user → autologin into the NightShift OS shell.

## Honest scope

This is a **Linux distribution** (Debian/Ubuntu-based), not a new kernel — the same sense in which
Ubuntu, RHEL, Amazon Linux, and Android are "operating systems." The novelty is the agentic
operating layer, not the kernel. To deploy on a real Arm VM: `qemu-img convert nightshift-os.raw`
to a cloud disk (Azure managed disk / AWS EBS) and launch an Arm instance from it, or `dd` it to
hardware. On a host with nested KVM the same image boots in seconds instead of minutes.
