# VelkyCecok27 Roadmap

Status legend: [ ] todo · [~] in progress · [x] done

The development sequence, in order:

1. Make the build system produce a reliable bootable ISO
2. Implement and test the security baseline
3. Develop the VelkyCecok27 Security Center
4. Build the VelkyCecok27 desktop experience (customization layer — see docs/architecture.md §7)
5. Add the installer, updater and recovery tools
6. Test on virtual machines, then real hardware

**Standing distinction:** VelkyCecok27 is a hardened Fedora distribution with a deeply
customized desktop experience — **not** a new desktop environment and **not** a
new kernel. Everything below the customization layer stays upstream.

## Step 1 — Reliable bootable ISO

- [x] Decide base architecture: **Fedora Atomic (bootc) target**, package-based ISO as Step-1 bridge — [ADR-0001](decisions/0001-atomic-vs-package-base.md)
- [x] Repository scaffold
- [ ] Build the ISO in a container with livemedia-creator (build/build-iso.sh, Fedora 45)
- [ ] Fix and re-run until `qemu`/`virt-install` boots the result to a live Plasma session
- [ ] Document the exact reproducible build command and pin it in docs/build.md

## Step 2 — Security baseline, implemented and tested

- [x] Baseline catalog with verification commands (docs/security-baseline.md)
- [x] Kickstart applies the full config/ tree; build-time verify hook passes (script-level; image run pending)
- [x] Installer guided default enforces encrypted Btrfs (interactive-defaults.ks)
- [x] First-boot service implemented: USBGuard policy generation + TPM enrollment offer (velkycecok27-firstboot)
- [ ] Run the actual build on a Fedora host and boot the ISO in a VM
- [ ] Anaconda guided install defaults to LUKS2 + Btrfs
- [ ] First-boot service: TPM 2.0 enrollment offer + USBGuard rule generation
- [ ] Every Verify command from the baseline passes inside the installed system
- [ ] Telemetry audit executed on the produced image, results committed

## Step 3 — VelkyCecok27 Security Center

- [x] v0.1 CLI: posture scanner (SELinux, LUKS, TPM *enrollment*, Secure Boot,
      firewall + policy, SSH, USBGuard + policy, crash reporting)
- [ ] v0.2 actions: firewall zones, USBGuard rule management, Flatpak permissions,
      update policy — all via polkit helpers, never a root GUI
- [ ] PySide6 GUI shell around the CLI core
- [ ] systemd service hardening review (`systemd-analyze security` < 5)

## Step 4 — VelkyCecok27 desktop experience

- [ ] VelkyCecok27 global theme: Plasma color scheme, window decorations, icon pack
- [ ] SDDM login screen theme
- [ ] System sounds + default wallpaper set
- [ ] KRunner as universal search: apps, files, settings, commands, web
- [ ] Workspace profile integration (gaming / productivity / school / battery)
- [ ] Sensible defaults opinionated pass: animations, transparency, panel layout,
      double-vs-single click, dark mode global

## Step 5 — Installer, updater, recovery

- [ ] Update policy UI: notify / apply-on-shutdown / manual (never forced reboots)
- [ ] Pre-update Btrfs snapshot + one-click rollback (builds on Atomic/ostree)
- [ ] Calamares installer option if Anaconda UX proves too unfriendly
- [ ] Recovery: boot-to-snapshot documented and tested

## Step 6 — Validation

- [ ] VM matrix: UEFI + Secure Boot, BIOS, NVIDIA GPU, laptop (TPM 2.0)
- [ ] Real hardware installs (2+ machines), friction log committed
- [ ] Outbound-connection smoke test results appended to docs/telemetry-audit.md

## Explicitly out of scope (revisit only after Step 6)

- Custom kernel, custom compositor, custom file manager
- Native (non-Flatpak) app permission enforcement
- Running Windows games without rebooting beyond what Proton already does
- Anything resembling anti-cheat evasion (hard no)
