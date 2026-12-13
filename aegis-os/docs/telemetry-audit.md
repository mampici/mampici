# Telemetry & Phone-Home Audit

**Claim we make to users:** VelkyCecok27 performs **zero telemetry, zero analytics,
zero remote diagnostics, zero unsolicited outbound connections beyond what the
user explicitly configures** (time sync, package updates, DNS).

**Claim status: untested.** The table below is the design commitment — every
component's intended state. It becomes evidence only when a built image has the
outbound-connection smoke test run against it and results are recorded at the
bottom of this file. Until then, treat control T1 as *configured*, not *tested*.

This document is the audit that backs the claim. Every network-capable
component in the base image is listed with its outbound behavior and its
configured state in VelkyCecok27. Re-run this audit on every release.

## Audit table

| Component | Upstream behavior | VelkyCecok27 state | Verify |
|---|---|---|---|
| dnf/librepo | `countme` sends weekly anonymized install counter | **countme=false**; `zchunk` metadata fetch only when updating | `grep countme /etc/dnf/dnf.conf` |
| PackageKit | periodic refresh; usage metrics off by default | enabled for update *notification* only, never auto-install | `pkcon get-transactions` |
| abrt | collects + can upload crash reports | **removed** from image | `rpm -q abrt` → not installed |
| systemd-coredump | writes local coredumps only | local only; upload disabled; retention 7 days | `coredumpctl` config |
| Fedora countme / mirrors | mirrorlist requests during update | unavoidable + anonymous; part of package updates the user triggers | — |
| chrony | NTP to pool.ntp.org | allowed (documented exception) | `chronyc sources` |
| systemd-resolved | DNS queries only when user browses | DoT enabled; no vendor DNS | `resolvectl` |
| NetworkManager | connectivity check to Fedora's server | **disabled** (provides "captive portal" UX; we accept the tradeoff, document it) | `nmcli general` config |
| KDE Plasma | user polling (opt-in), Potd provider fetches wallpaper | poll disabled; static default wallpaper | `kwriteconfig5 --file ca.kde.global` review |
| Discover | update check + app metadata fetch | user-triggered only; auto-refresh disabled | Discover settings |
| Firefox (if shipped) | telemetry, pings, Safe Browsing | policies.json: telemetry off, studies off, ping off; Safe Browsing user-selectable | `distribution/policies.json` |
| Flatpak | flathub metadata fetch on update/search | user-triggered only | — |
| fwupd | firmware metadata + update checks | user-triggered only; vendor metadata signed | `fwupdmgr get-remotes` |
| kernel (random) | none | — | — |

## Rules for any future component

1. Any new package with outbound capability must be added to this table **in the same PR**.
2. Opt-out must be default and must be verifiable by a command in this table.
3. Anything that phones home without an audit row is a release blocker.

## Outbound-connection smoke test

Run on a fresh installed system with user applications closed:

```bash
sudo ss -tnp | grep -v -E '(chrony|resolved)'
```

Expected: no established outbound connections. Investigate every hit.
Record result + date + image version here:

| Image | Date | Result |
|---|---|---|
| velkycecok27-0.1.0 | (pending first build) | — |
