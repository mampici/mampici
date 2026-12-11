#!/usr/bin/env bash
# Xunil ISO build entry point. Run from build/ on a Fedora host with podman.
#
# Path wiring (single source of truth):
#   - the repository is mounted read-only at /xunil inside the container
#   - %post --nochroot in the kickstart copies build/config -> $INSTALL_ROOT/etc/xunil
#   - chrooted %post applies files from /etc/xunil and runs /etc/xunil/verify-baseline.sh
#
# Environment:
#   FEDORA_RELEASE  target release (default 45)
#   LMC_ISO         path to a local Fedora Everything/netinst ISO (skips network repo)
set -euo pipefail
cd "$(dirname "$0")"

FEDORA_RELEASE="${FEDORA_RELEASE:-45}"
VERSION="$(cat ../VERSION 2>/dev/null || echo 0.1.0)"
OUT_DIR="../out"
REPO_ROOT="$(cd .. && pwd)"
REPO_URL="https://download.fedoraproject.org/pub/fedora/linux/releases/${FEDORA_RELEASE}/Everything/x86_64/os/"
mkdir -p "$OUT_DIR" work

echo "==> Xunil ${VERSION}: building ISO from Fedora ${FEDORA_RELEASE}"

# No private key material may ever enter the build context
if find "$REPO_ROOT" -type f \( -name '*.key' -o -name '*.pem' \) ! -name '*.pub' | grep -q .; then
  echo "FATAL: private key material present in repository. Remove it." >&2
  exit 1
fi

LMC_ARGS=(
  --make-iso
  --project "Xunil"
  --releasever "$FEDORA_RELEASE"
  --volid "XUNIL"
  --kickstart /xunil/build/kickstart/xunil.ks
  --resultdir /work/result
)

if [ -n "${LMC_ISO:-}" ]; then
  [ -f "$LMC_ISO" ] || { echo "FATAL: LMC_ISO=$LMC_ISO is not a file" >&2; exit 1; }
  cp "$LMC_ISO" "work/$(basename "$LMC_ISO")"
  LMC_ARGS+=(--iso "/work/$(basename "$LMC_ISO")")
else
  LMC_ARGS+=(--source "$REPO_URL")
fi

# Passing the args as one env string is intentional: paths above contain no spaces.
podman run --rm --privileged \
  -e FEDORA_RELEASE \
  -e LMC_ARGS_STR="${LMC_ARGS[*]}" \
  -v "$REPO_ROOT":/xunil:ro \
  -v "$PWD/work":/work:Z \
  "fedora:${FEDORA_RELEASE}" bash -ceu '
    dnf install -y livemedia-creator >/dev/null
    livemedia-creator $LMC_ARGS_STR
  '

mv work/result/*.iso "$OUT_DIR/xunil-${VERSION}-x86_64.iso"
( cd "$OUT_DIR" && sha256sum "xunil-${VERSION}-x86_64.iso" > SHA256SUMS )
echo "==> Done: $OUT_DIR/xunil-${VERSION}-x86_64.iso"
echo "==> Next: test in a VM (docs/build.md), then run every Verify command from docs/security-baseline.md"
