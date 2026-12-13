# VelkyCecok27 Security Baseline

Every item below is **enabled by default** in the image. Each has a rationale and
a verification command. If you can't verify it, it isn't done.

## Status legend — trust levels for every control

- **implemented** — code + config in this repo, and the Security Center check exists
- **configured** — config ships in the image, but the Verify command has not run on a built image
- **planned** — designed here, not built
- **tested** — the Verify command passed on a built image. **Nothing has this status yet.**

A control may never be advertised above its status. Score output in the Security
Center treats `mandatory` controls differently from `advisory` ones (see below).

| # | Status | Note |
|---|---|---|
| B1 | configured | encrypted-Btrfs guided default via `interactive-defaults.ks`; user could still uncheck it in the UI (recorded as explicit downgrade); passphrase is user-set |
| B2 | planned | first-boot TPM enrollment service not built yet |
| B3 | configured | LUKS2 keyslot + passphrase flow via installer default |
| B4 | planned | signing infra pending (sbctl alone is not a setup) |
| B5 | planned | kernel lockdown args not in image build yet |
| B6 | planned | depends on B5 |
| M1 | implemented | SELinux enforcing in kickstart + interactive defaults; check exists |
| M2 | planned | lands with ADR-0001 Atomic migration |
| M3 | configured | Flatpak-first; no permissive grants shipped |
| M4 | planned | our services not systemd-hardened yet |
| M5 | decided | userns kept for browsers/Flatpak; compensated by SELinux |
| N1 | implemented | firewalld default-deny config + policy-aware check |
| N2 | implemented | sshd disabled+masked in kickstart; check exists |
| N3 | planned | DoT scheduled v2 |
| N4 | planned | MAC randomization config not shipped yet |
| N5 | planned | v2 research |
| D1 | configured | USBGuard config ships (default-block); first-boot rule generation not built |
| D2 | planned | screen-lock enforcement defaults not shipped |
| D3 | planned | IOMMU kernel args not shipped |
| D4 | planned | thunderbolt policy not shipped |
| U1 | implemented | local accounts only, no account wizard |
| U2 | implemented | wheel+sudo defaults; sshd masked |
| U3 | configured | microcode packages in base |
| U4 | configured | offline update policy pending Atomic migration |
| U5 | configured | snapper ships; snapshot-on-update pending Atomic |
| U6 | configured | fstrim.timer standard on Fedora |
| U7 | implemented | compiler exclusions in kickstart + verify hook |
| T1 | configured | audit table is the design commitment; no image tested yet |
| T2 | implemented | abrt excluded + masked; check exists |
| T3 | implemented | dnf countme=false + verify hook |
| T4 | implemented | only Fedora repos in kickstart |
| T5 | configured | chrony + pool default |

Severities used by the Security Center:

- **mandatory** — the system is not considered secure without it: `B1`, `B2`, `B4`, `M1`, `N1`
- **important** — expected on every machine: `N2`, `D1`, `T2`
- **advisory** — best-effort context: everything else

## Boot & disk

| # | Control | Implementation | Verify |
|---|---|---|---|
| B1 | Full-disk encryption (LUKS2, aes-xts-plain64, 512-bit key) | Anaconda/Calamares guided partitioning, mandatory | `lsblk -o NAME,FSTYPE` → `crypto_LUKS` |
| B2 | TPM 2.0-sealed LUKS key | `systemd-cryptenroll --tpm2-device=auto --tpm2-pcrs=0+2+7` | `systemd-cryptenroll --tpm2-device=auto` lists policy |
| B3 | Recovery passphrase always enrolled | Same installer step; never TPM-only | `cryptsetup luksDump /dev/nvme*n*p2` → 2 keyslots |
| B4 | Secure Boot required | Signed shim→GRUB→kernel chain; image refuses to enable unsigned modules | `mokutil --sb-state` → enabled |
| B5 | Kernel lockdown (integrity) | `lsm=lockdown,integrity` / kernel config | `cat /sys/kernel/security/lockdown` → `[integrity]` |
| B6 | Signed kernel modules only | Lockdown enforces; no DKMS in base (NVIDIA documented exception, signed via MOK) | `dmesg \| grep -i lockdown` |

## Mandatory access control & isolation

| # | Control | Implementation | Verify |
|---|---|---|---|
| M1 | SELinux enforcing | Fedora default; never permissive in releases | `getenforce` → `Enforcing` |
| M2 | Immutable /usr | Atomic image / `ostree` read-only | `test -w /usr && echo BAD` |
| M3 | Flatpak sandbox default | No `--filesystem=home`, no `--device=all`, no `--allow=multiarch` grants in default installs | `flatpak permissions` review |
| M4 | systemd sandboxing on our services | `ProtectSystem=strict`, `PrivateTmp=yes`, `ProtectHome=read-only`, `CapabilityBoundingSet=`, `NoNewPrivileges=yes` | `systemd-analyze security velkycecok27-profiles.service` < 5 |
| M5 | user namespaces restricted (sysctl) | `kernel.unprivileged_userns_clone=0` **unless** Flatpak/browser breakage observed — see note | sysctl check |

> Note on M5: Chrome/Chromium and Flatpak rely on unprivileged userns for their
> own sandboxes. Before shipping =0, test browser sandbox. If kept =1, compensate
> with SELinux. Decision logged in telemetry-audit as an open item.

## Network

| # | Control | Implementation | Verify |
|---|---|---|---|
| N1 | firewalld default-deny inbound | `public` zone, no services | `firewall-cmd --list-all` |
| N2 | No listening services in base | sshd disabled & masked | `ss -tlnp` → empty (except session services) |
| N3 | DNS over TLS | systemd-resolved, `DNSOverTLS=opportunistic` → `yes` in v2 | `resolvectl status` |
| N4 | MAC randomization (Wi-Fi) | NetworkManager `wifi.cloned-mac-address=stable` per-connection default | `nmcli connection show` |
| N5 | Outbound firewall for apps | v2 feature: per-app network policy via nftables + namespaces (research) | — |

## Devices & physical

| # | Control | Implementation | Verify |
|---|---|---|---|
| D1 | USBGuard default-block new devices | `usbguard` service, implicit target `block`, first-boot generates permanent rules for present devices | `usbguard list-devices` |
| D2 | Screen lock enforced | 5 min idle → lock; password required | KDE power/kwallet settings |
| D3 | DMA protection | `iommu=on` `intel_iommu=on`/`amd_iommu=on` kernel args | `dmesg \| grep -i iommu` |
| D4 | Thunderbolt security level | `boltd` `user` authorization level | `boltctl` |

## Users, auth, updates

| # | Control | Implementation | Verify |
|---|---|---|---|
| U1 | Local accounts only; no forced online account | No GNOME/Microsoft-style account wizard; KDE account exists locally | — |
| U2 | sudo with wheel group; root login disabled | Fedora defaults; `PermitRootLogin no` if ssh ever enabled | `sudo -l` |
| U3 | Automatic microcode updates | `amd-microcode`/`intel-microcode` in base | `dmesg \| grep microcode` |
| U4 | Updates: user-controlled, atomic, rollback-ready | rpm-ostree/`bootc` offline updates; notify-only default | `rpm-ostree status` |
| U5 | Pre-update snapshot | Automatic Btrfs snapshot on each update | `snapper list` / deployment list |
| U6 | fstrim weekly (encrypted SSD) | `fstrim.timer` enabled | `systemctl status fstrim.timer` |
| U7 | No compilers/build tools in base image | gcc, make, kernel headers absent; developers install via Flatpak/toolbox | `which gcc` → empty |

## Telemetry & privacy

| # | Control | Implementation | Verify |
|---|---|---|---|
| T1 | Zero telemetry | See docs/telemetry-audit.md — audited package list, all opt-out switches off | audit doc |
| T2 | No crash reporting to third parties | `abrt` disabled/removed | `systemctl is-enabled abrtd` → disabled |
| T3 | dnf `countme` off | `countme=false` in dnf.conf | grep dnf.conf |
| T4 | No third-party repos by default | Only Fedora + our signed repo | `dnf repolist` |
| T5 | Clock sync without vendor servers | NTP pool only | `chronyc sources` |

## Posture score

Security Center computes a 0–100 score from B1–B6, M1–M4, N1–N3, D1–D2, U4–U5.
Score is informational; nothing auto-downgrades security to raise it.

## Hardening not done in v1 (documented for honesty)

- Full IMA/EVM appraisal of every binary (large performance/complexity cost)
- userspace-only boot (`systemd-stub` UKI) — planned when FedoraAtomic flow stabilizes
- Per-app outbound network firewall (v2 research item)
- Verified boot attestation for remote services (v3)
