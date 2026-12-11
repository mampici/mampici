# Building the Xunil ISO

## Prerequisites (build host)

- Fedora 45+ (current stable; `FEDORA_RELEASE` env var overrides) with podman and ~20 GB free disk
- No root needed for the containerized build

```bash
sudo dnf install -y podman make
```

## Build

```bash
cd build
./build-iso.sh            # produces ../out/xunil-os-<version>-x86_64.iso
```

What build-iso.sh does:

1. Runs a Fedora toolbox container with livemedia-creator.
2. Applies `build/config/` (sysctls, firewalld, USBGuard, dnf.conf) into the image root.
3. Runs `build/kickstart/xunil.ks` — package set + Anaconda defaults
   (LUKS2 mandatory, Btrfs, no telemetry).
4. Verifies the security baseline checklist programmatically before packaging
   (fails the build if a control is not verifiable).
5. Emits ISO + SHA256SUMS into `../out/`.

## Testing the ISO

```bash
# boot in a VM (UEFI, 4 GB RAM, 30 GB disk)
virt-install --name xunil-test --memory 4096 --vcpus 2 \
  --disk size=30 --cdrom out/xunil-os-0.1.0-x86_64.iso \
  --os-variant fedora45 --boot uefi
```

Then verify, inside the installed VM, the commands from
`docs/security-baseline.md` (each control has a Verify column).

## Secure Boot signing (dev key flow)

```bash
# one-time, on the test machine
sbctl create-keys
sbctl enroll-keys --microsoft     # careful: --microsoft keeps VMR firmware bootable
sbctl sign-all
```

## Signing keys policy

- Dev images: Xunil test key, documented MOK enrollment.
- Releases: keys generated in an offline signing environment, never in CI.
  This repo contains **no private keys** (checked by build script).
