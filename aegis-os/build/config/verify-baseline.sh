#!/usr/bin/env bash
# Build-time baseline verification. Fails the build if a control can't be verified.
set -euo pipefail
fail() { echo "BASELINE FAIL: $1" >&2; exit 1; }
# dnf countme off
grep -q '^countme=false' /etc/dnf/dnf.conf || fail "dnf countme not disabled"
# abrt absent
rpm -q abrt >/dev/null 2>&1 && fail "abrt must not be in the image"
# hardening sysctls applied
[ -f /etc/sysctl.d/70-aegis-hardening.conf ] || fail "hardening sysctls missing"
# usbguard config present
[ -f /etc/usbguard/usbguard-daemon.conf ] || fail "usbguard config missing"
# firewalld default zone
grep -q '^DefaultZone=public' /etc/firewalld/firewalld.conf || fail "firewalld not default-deny"
echo "Baseline verification passed."
