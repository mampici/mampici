# VelkyCecok27

A privacy-first, security-hardened, bloat-free Linux distribution built on Fedora + KDE Plasma + Wayland.

**Design principles, in strict priority order:**

1. **Security** — every default decision favors security over convenience
2. **Privacy** — zero telemetry, zero phone-home, published audit trail
3. **Minimalism** — no bloatware, no preinstalled junk, small attack surface
4. **Usability** — a normal person must be able to use it day-to-day

---

## What VelkyCecok27 is (and is not)

| VelkyCecok27 **is** | VelkyCecok27 **is not** |
|---|---|
| A carefully configured Fedora remix | A new kernel or new OS from scratch |
| An immutable, rollback-capable system | A from-scratch desktop environment |
| A set of security/privacy tools + defaults | A Windows clone |
| Fully open source (MIT for our code) | A proprietary-anything product |

The build philosophy: **do not write what already exists**. Every component in the
stack is existing, audited, upstream-maintained software. Our work is the
configuration, the integration, and the two tools that are genuinely missing
(Security Center, Workspace Profiles).

## Stack

| Component | Technology | Why |
|---|---|---|
| Base | Fedora Atomic (bootc) — see [ADR-0001](docs/decisions/0001-atomic-vs-package-base.md) | SELinux enforcing by default, fast kernel/microcode updates, signed boot chain, atomic updates + rollback |
| Current build (Step-1 bridge) | Package-based Fedora via livemedia-creator | Validates kickstart + baseline in VMs while the Atomic pipeline lands |
| Desktop | KDE Plasma | Most complete feature set (taskbar, search, dark mode, personalization) = least code to write |
| Display | Wayland | Memory isolation between windows, no legacy X11 attack surface |
| Filesystem | Btrfs | Snapshots → system restore + pre-update snapshots |
| App format | Flatpak (primary) | Sandboxing + the permission system (portals) comes for free |
| Windows apps | Steam + Proton, Gamescope | Gaming layer |
| Installer | Anaconda (Fedora native) / Calamares | Standard, supports LUKS |
| Our tools | Python 3 + Qt (PySide6) | Matches KDE/Qt stack |

## Security baseline (summary)

- LUKS2 full-disk encryption, **TPM 2.0-sealed** (`systemd-cryptenroll`)
- **Secure Boot** with our own signed key hierarchy, kernel `lockdown` mode
- **SELinux enforcing**, immutable `/usr`
- **USBGuard**: USB devices are whitelisted; new devices require approval
- **firewalld**: default-deny incoming, explicitly documented exceptions
- **No third-party repos enabled by default**; Flatpak only, sandboxed
- **Zero telemetry** — see [docs/telemetry-audit.md](docs/telemetry-audit.md)
- Hardened sysctls, SSH off, no compilers in base image

Full list with rationale: [docs/security-baseline.md](docs/security-baseline.md)

## Repository layout

```
build/       ISO build recipes (kickstart) and build container
config/      System configuration tree applied at image build time
docs/        Architecture, security baseline, telemetry audit, roadmap
profiles/    Workspace profile definitions (gaming, productivity, ...)
src/         Our tools: Security Center, Workspace Profiles daemon
```

## Implementation status (read this before trusting any claim above)

Nothing in this repository has produced a tested image yet. The project tracks
four honest states — **implemented** (code+config in repo), **configured**
(config shipped, needs image verification), **tested** (passed its Verify
command on a built image — none yet), **planned** (designed only). Per-control
status lives at the top of [docs/security-baseline.md](docs/security-baseline.md);
architecture decisions live in [docs/decisions/](docs/decisions/).

## Build the ISO

See [docs/build.md](docs/build.md). Short version (needs a Fedora host, ~20 GB disk):

```bash
cd build
./build-iso.sh
```

## Roadmap

See [docs/roadmap.md](docs/roadmap.md). Phase 1 goal: a bootable, installable ISO
with the full security baseline enabled by default.

## License

Our code: MIT. Everything we configure remains under its upstream license.
