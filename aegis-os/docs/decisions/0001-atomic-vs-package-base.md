# ADR-0001: Fedora Atomic (bootc) vs conventional package-based Fedora

Status: **decided — Atomic is the target; conventional ISO is the Step-1 bridge**
Date: 2026-12-11

## Decision

VelkyCecok27 targets **Fedora Atomic (Kinoite-style, bootc-based)** as its base
architecture. The current livemedia-creator package-based ISO build remains the
**Step-1 stepping stone** for validating the security baseline in a VM, but it
is explicitly *not* the final architecture and no release will be cut from it.

## Rationale

Atomic directly provides three core VelkyCecok27 requirements:

1. **Rollback** — atomic deployments mean a bad update can never leave the
   system unbootable (GRUB offers the previous deployment).
2. **Immutable `/usr`** — shrinks attack surface, satisfies baseline control M2.
3. **Atomic offline updates** — user-controlled updates without a broken
   half-updated state (baseline U4/U5).

A conventional package-based base would require re-implementing snapshot and
rollback semantics on top of DNF, poorly.

## Consequences and constraints

- App delivery is **Flatpak-first** (already our model); system CLI tooling
  goes in **toolboxes/containers**, not the base image.
- Kernel modules out of tree (e.g. NVIDIA DKMS) cannot be layered casually:
  handled at image build time in the OCI recipe, never on the user's machine.
- The installer path changes: **bootc-image-builder / Anaconda + bootc**
  replaces the classic live-installer flow for release images. The
  interactive-defaults.ks (encrypted Btrfs default) carries over conceptually.
- Rollback/update UI work (roadmap Step 5) is built **after** the migration;
  building it on DNF first would be throwaway work.

## Migration plan (ordered)

1. [ ] Validate the package-based Step-1 ISO boots in a VM and passes baseline
       checks (proves kickstart + config tree correctness, reusable later).
2. [ ] Write the Containerfile that turns the same config tree into a bootc OCI
       image derived from the current Fedora Atomic (Kinoite) image.
3. [ ] Produce installable media with bootc-image-builder; re-run baseline
       verification inside it.
4. [ ] Switch roadmap Step 1 to "done" only when Atomic media boots and passes.

## What this does NOT change

Security baseline, config tree, tools (Security Center, workspace profiles),
telemetry audit, and the Plasma customization layer are all
base-architecture-agnostic and continue unchanged.
