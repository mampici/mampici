# AegisOS Roadmap

Status legend: [ ] todo · [~] in progress · [x] done

## Phase 0 — Learn the base (2–4 weeks, human work)

- [ ] Install **Fedora Atomic/Silverblue or Fedora KDE** on real hardware (or spare SSD)
- [ ] Live in it daily for 2 weeks; write down every friction point in `docs/friction.md`
- [ ] Practice the LUKS + TPM flow on a test machine:
      `systemd-cryptenroll --tpm2-device=auto --tpm2-pcrs=0+2+7`
- [ ] Enroll a test Secure Boot key (`sbctl` / `mokutil`), sign a kernel, boot with lockdown on
- [ ] Get familiar with rpm-ostree: rebase, rollback, layering (and why we avoid layering)

## Phase 1 — Buildable ISO with security baseline (the real v1)

- [x] Repository scaffold (this repo)
- [x] Security baseline catalog with verification commands
- [ ] Kickstart builds a bootable ISO in a container (build/build-iso.sh)
- [ ] Anaconda guided install defaults to LUKS2 + Btrfs
- [ ] First-boot service: TPM enrollment offer + USBGuard rule generation
- [ ] config/ tree applied and verified by build-time checks
- [ ] Telemetry audit executed on the produced image, results committed
- [ ] Produce release 0.1.0, install on 2 machines, document friction

## Phase 2 — Our tools

- [ ] security-center v0.1: read-only posture view (score + per-control status)
- [ ] security-center v0.2: actions (toggle firewall zones, regenerate USBGuard rules,
      manage Flatpak permissions, update policy)
- [ ] workspace-profiles v0.1: profiles gaming/productivity/school/battery,
      daemon + CLI switch command
- [ ] KDE integration: profile switcher widget in system tray

## Phase 3 — Polish & differentiation

- [ ] AegisOS theme: icons, wallpapers, dark/light, sounds, Plasma color scheme
- [ ] Gaming profile end-to-end: gamescope session, MangoHud overlay toggle,
      Steam + Proton preinstalled, background services suspended
- [ ] Per-app network firewall (research: nftables + network namespaces)
- [ ] Live dashboard (may just wrap Mission Center initially — honest wiring)
- [ ] Calamares installer option (if Anaconda UX proves too unfriendly)

## Explicitly out of scope (revisit only after Phase 3)

- Custom kernel, custom compositor, custom file manager
- Native (non-Flatpak) app permission enforcement
- Running Windows games without rebooting beyond what Proton already does
- Anything resembling anti-cheat evasion (hard no)
