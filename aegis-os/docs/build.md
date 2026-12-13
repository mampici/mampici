# Building the VelkyCecok27 ISO

## Prerequisites (build host)

- Fedora 45+ (current stable; `FEDORA_RELEASE` env var overrides) with podman and ~20 GB free disk
- No root needed for the containerized build

```bash
sudo dnf install -y podman make
```

## Build

```bash
cd build
./build-iso.sh            # produces ../out/velkycecok27-os-<version>-x86_64.iso
```

What build-iso.sh does:

1. Runs a Fedora toolbox container with livemedia-creator.
2. Applies `build/config/` (sysctls, firewalld, USBGuard, dnf.conf) into the image root.
3. Runs `build/kickstart/velkycecok27.ks` — package set + Anaconda defaults
   (LUKS2 mandatory, Btrfs, no telemetry).
4. Verifies the security baseline checklist programmatically before packaging
   (fails the build if a control is not verifiable).
5. Emits ISO + SHA256SUMS into `../out/`.

## Testing the ISO

```bash
# boot in a VM (UEFI, 4 GB RAM, 30 GB disk)
virt-install --name velkycecok27-test --memory 4096 --vcpus 2 \
  --disk size=30 --cdrom out/velkycecok27-os-0.1.0-x86_64.iso \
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

- Dev images: VelkyCecok27 test key, documented MOK enrollment.
- Releases: keys generated in an offline signing environment, never in CI.
  This repo contains **no private keys** (checked by build script).

## Write the ISO to USB (for the Lenovo install)

```bash
# identify the USB stick carefully (will be wiped!); example: /dev/sdX
lsblk -o NAME,SIZE,MODEL,TRAN
sudo dd if=out/velkycecok27-0.1.0-x86_64.iso of=/dev/sdX bs=4M status=progress oflag=sync
```

Or use Fedora Media Writer / Ventoy if you prefer a GUI.

## Lenovo install checklist

1. **Back up first.** The installer will partition the target disk.
2. Boot into BIOS/UEFI (`F2`/`F1` depending on model; `F12` = boot menu).
3. **Secure Boot: temporarily disable it** until VelkyCecok27 has its own
   signed boot chain (baseline B4 is `planned`). Re-enable after Step 2 lands.
4. Confirm **TPM 2.0 is present and enabled** (Security → TPM). The first-boot
   service will offer TPM enrollment of the LUKS key.
5. Boot the USB in **UEFI mode**, not Legacy.
6. In Anaconda: choose guided partitioning — encrypted Btrfs is the default;
   set a strong disk passphrase and **do not lose it** (it is the recovery
   method if TPM unsealing ever fails).
7. After first login, verify with:
   `velkycecok27-security-center` and `usbguard list-devices`.

## VM test loop (before touching the Lenovo)

```bash
virt-install --name velkycecok27-test --memory 4096 --vcpus 2 \
  --disk size=30 --cdrom out/velkycecok27-0.1.0-x86_64.iso \
  --os-variant fedora45 --boot uefi
```

Repeat until: live session boots → install completes → reboot lands in the
installed system → `velkycecok27-security-center` runs. Only then use the USB.
