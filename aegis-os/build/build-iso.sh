#!/usr/bin/env bash
# AegisOS ISO build entry point. Run from build/ on a Fedora host with podman.
set -euo pipefail
cd "$(dirname "$0")"

VERSION="$(cat ../VERSION 2>/dev/null || echo 0.1.0)"
OUT_DIR="../out"
REPO_ROOT="$(cd .. && pwd)"
mkdir -p "$OUT_DIR"

echo "==> AegisOS ${VERSION}: building ISO (containerized)"

# Verify no private key material in repo before anything else
if find "$REPO_ROOT" -type f \( -name '*.key' -o -name '*.pem' \) ! -name '*.pub' | grep -q .; then
  echo "FATAL: private key material present in repository. Remove it." >&2
  exit 1
fi

podman run --rm --privileged \
  -v "$REPO_ROOT":/aegis:ro \
  -v "$PWD/work":/work:Z \
  fedora:40 bash -c '
    set -euo pipefail
    dnf install -y livemedia-creator git >/dev/null
    mkdir -p /work/cfg
    cp -a /aegis/build/config /work/cfg/config
    livemedia-creator \
      --make-iso --make-disk=false \
      --iso=/work/Fedora-Everything.iso \  # see docs/build.md note (A)
      --kickstart=/aegis/build/kickstart/aegis.ks \
      --resultdir=/work/result
  ' || {
    echo "See docs/build.md note (A): pin the Fedora Everything ISO URL in build-iso.sh." >&2
    exit 1
  }

mv work/result/*.iso "$OUT_DIR/aegis-os-${VERSION}-x86_64.iso"
( cd "$OUT_DIR" && sha256sum "aegis-os-${VERSION}-x86_64.iso" > SHA256SUMS )
echo "==> Done: $OUT_DIR/aegis-os-${VERSION}-x86_64.iso"
echo "==> Next: test in VM, then run the verify commands from docs/security-baseline.md"
