#!/usr/bin/env bash
# Xunil ISO build entry point. Run from build/ on a Fedora host with podman.
#
# Path wiring (single source of truth):
#   - the repository is mounted read-only at /aegis inside the container
#   - %post --nochroot in the kickstart copies build/config -> $INSTALL_ROOT/etc/xunil
#   - chrooted %post applies files from /etc/xunil and runs /etc/xunil/verify-baseline.sh
set -euo pipefail
cd "$(dirname "$0")"

FEDORA_RELEASE="${FEDORA_RELEASE:-45}"
VERSION="$(cat ../VERSION 2>/dev/null || echo 0.1.0)"
OUT_DIR="../out"
REPO_ROOT="$(cd .. && pwd)"
REPO_URL="https://download.fedoraproject.org/pub/fedora/linux/releases/${FEDORA_RELEASE}/Everything/x86_64/os/"
mkdir -p "$OUT_DIR"

echo "==> Xunil ${VERSION}: building ISO from Fedora ${FEDORA_RELEASE}"

# No private key material may ever enter the build context
if find "$REPO_ROOT" -type f \( -name '*.key' -o -name '*.pem' \) ! -name '*.pub' | grep -q .; then
  echo "FATAL: private key material present in repository. Remove it." >&2
  exit 1
fi

# Optional: use a local Everything ISO instead of the network repo:
#   LMC_ISO=/path/to/Fedora-Everything-netinst-x86_64-45-*.iso ./build-iso.sh
LMC_SOURCE_ARGS=(--source "$REPO_URL")
if [ -n "${LMC_ISO:-}" ]; then
  LMC_SOURCE_ARGS=(--iso "$LMC_ISO")
fi

podman run --rm --privileged \
  -e FEDORA_RELEASE \
  -v "$REPO_ROOT":/xunil:ro \
  -v "$PWD/work":/work:Z \
  "fedora:${FEDORA_RELEASE}" bash -ceu '
    dnf install -y livemedia-creator >/dev/null
    livemedia-creator \
      --make-iso \
      --project "Xunil" \
      --releasever "${FEDORA_RELEASE}" \
      --volid "XUNIL" \
      --kickstart /xunil/build/kickstart/xunil.ks \
      '"$( [ -n "${LMC_ISO:-}" ] && echo '--iso /work/netinst.iso' || echo '--source '"$REPO_URL" )"'

      --resultdir /work/result
  '

mv work/result/*.iso "$OUT_DIR/xunil-${VERSION}-x86_64.iso"
( cd "$OUT_DIR" && sha256sum "xunil-${VERSION}-x86_64.iso" > SHA256SUMS )
echo "==> Done: $OUT_DIR/xunil-${VERSION}-x86_64.iso"
echo "==> Next: test in a VM (docs/build.md), then run every Verify command from docs/security-baseline.md"
