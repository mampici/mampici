# VelkyCecok27 Architecture

## 1. Layer model

```
┌─────────────────────────────────────────────────┐
│  Our tools (Python/Qt)                          │
│  Security Center · Workspace Profiles           │
├─────────────────────────────────────────────────┤
│  Desktop: KDE Plasma (Wayland) + our theme      │
│  KRunner search · Discover (Flatpak) · Dolphin  │
├─────────────────────────────────────────────────┤
│  App layer: Flatpak-first, sandboxed (portals)  │
│  Steam + Proton + Gamescope for gaming          │
├─────────────────────────────────────────────────┤
│  System: SELinux enforcing · systemd · USBGuard │
│  firewalld · fstrim · power-profiles-daemon     │
├─────────────────────────────────────────────────┤
│  Base: Fedora Atomic (rpm-ostree), Btrfs, LUKS2 │
│  TPM 2.0-sealed, Secure Boot, kernel lockdown   │
├─────────────────────────────────────────────────┤
│  Hardware (upstream kernel + linux-firmware)    │
└─────────────────────────────────────────────────┘
```

Everything below the "Our tools" line is upstream software. We maintain
**configuration**, not forks. This is a deliberate constraint: it keeps the
security update surface on upstream's shoulders and keeps our maintenance
burden proportional to a small team (initially: one person).

## 2. Immutability and rollback

Base: **Fedora Atomic (bootc) — decided in ADR-0001**. Status: **planned**
(migration plan in the ADR). The current ISO build is the package-based Step-1
bridge: it proves the kickstart, config tree and baseline in VMs, and no release
will be cut from it.

- `/usr` is read-only; applications live in Flatpaks; `/etc` and `/home` writable.
- Updates are atomic image deployments. A failed update cannot brick the system:
  boot back into the previous deployment from the GRUB menu.
- Each update takes an automatic Btrfs snapshot first. Combined with
  `bootc`/`rpm-ostree` rollback, this satisfies the "system snapshots" and
  "no forced/broken updates" requirements without custom code.

Update policy (user-controlled, enforced by us):
- Default: **notify only**. Never auto-reboot.
- Settings page offers: notify / download+apply on shutdown / fully manual.
- Security-only updates may be highlighted but still require user action.

## 3. Secure Boot and measured boot chain

```
UEFI firmware
  └─ PK / KEK / db (VelkyCecok27 keys, or distro shim keys in dev)
      └─ shim (signed)
          └─ GRUB (signed)
              └─ kernel + initramfs (signed)
                  └─ kernel lockdown=integrity mode
                      └─ TPM 2.0 PCRs measure each stage
                          └─ LUKS2 keyslot policy bound to PCRs 0,2,7
```

- Dev builds sign with an VelkyCecok27 test key that the user enrolls once
  (`mokutil`/systemd-boot flow documented in docs/build.md).
- TPM-sealed LUKS: `systemd-cryptenroll --tpm2-device=auto --tpm2-pcrs=0+2+7`.
  If bootloader, kernel, or Secure Boot policy changes → PCR values change →
  key unseals nothing → fallback to passphrase prompt. This is the correct
  security behavior, not a bug.
- LUKS passphrase is still enrolled as recovery method. Never ship without it.

## 4. App sandbox / permission model

- Flatpak is the primary (and, in v1, only) app source. Portals mediate
  microphone, camera, files, and network-adjacent access; users manage grants
  with a permissions UI (bundled Flatseal, integrated into Security Center).
- Native (non-Flatpak) apps are only installable from our signed repo, if we
  ever ship one. In v1: not at all. This keeps the "application permissions"
  feature honest — we don't fake per-app permissions for unsandboxed apps.

## 5. Services / background processes

- Base image services are audited and minimized; `systemd-analyze security`
  runs in CI on the image config; every enabled service must either be
  sandboxed (systemd directives) or justified in docs/security-baseline.md.
- Workspace Profiles daemon toggles service sets per profile rather than
  shipping them all always-on.

## 6. Our tools

### security-center (Python + PySide6)
Single window, sections: Overview ( posture score ), Encryption, Secure Boot,
Firewall, USBGuard, App permissions, Updates policy, Telemetry proof.
Reads state via `pkexec`-gated helper scripts; never runs as root itself.

### workspace-profiles (Python daemon + CLI)
Declarative profile files in /usr/share/velkycecok27/profiles (also in profiles/ here).
On switch: applies power profile, enables/disables its service set, adjusts
notification policy, theme, and startup apps. State kept in
`~/.config/velkycecok27/current-profile`.

## 7. The VelkyCecok27 desktop experience (customization layer)

VelkyCecok27 does **not** replace Plasma — it heavily customizes it. A new desktop
environment is a decade-scale project; a customization layer is a Phase-4-sized
project with 95% of the visible identity payoff.

What the VelkyCecok27 desktop experience means, concretely:

- **Global theme**: our own Plasma color scheme (dark default, light variant),
  window decorations, Aurorae theme, icon pack, cursors
- **Login screen**: a branded SDDM theme matching the desktop
- **Defaults, opinionated**: animations, corner radius, transparency, panel
  layout, dark mode everywhere, fonts, system sounds
- **Universal search**: KRunner configured to cover apps, files, settings,
  commands and the web in one place
- **Workspace profiles**: the profile switcher drives theme + notifications +
  power + services (see src/workspace-profiles)
- **Consistency rule**: everything visible ships with one design language — no
  mixed legacy UI (the Windows "Control Panel problem" cannot occur: we ship
  only Plasma's Qt/Kirigami apps)

Mechanism: shipped as a Plasma Global Theme package plus kdeglobals/SDDM config
in `config/kde/`, applied at image build time and overridable by the user.
Anything the user changes stays changed — we set defaults, not locks.

## 8. What we deliberately do NOT build

- File manager, task manager, search, app store — KDE ships excellent ones.
- A display server or compositor — Wayland + KWin.
- Native-app permission enforcement — research-grade, out of scope.
- Driver management UI — firmware ships via `linux-firmware`; NVIDIA via
  documented RPM Fusion step at install time.
