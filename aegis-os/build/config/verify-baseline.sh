#!/usr/bin/env bash
# Build-time baseline verification. Runs inside the image root (chrooted %post).
# Fails the image build if a control cannot be verified.
set -euo pipefail
fail() { echo "BASELINE FAIL: $1" >&2; exit 1; }

# SELinux enforcing in image config
grep -q '^SELINUX=enforcing' /etc/selinux/config 2>/dev/null \
  || fail "SELinux not enforcing in /etc/selinux/config"

# dnf: telemetry counters off
grep -q '^countme=false' /etc/dnf/dnf.conf || fail "dnf countme not disabled"

# abrt must be absent or masked
rpm -q abrt >/dev/null 2>&1 && fail "abrt must not be in the image"

# hardened sysctls applied
[ -f /etc/sysctl.d/70-velkycecok27-hardening.conf ] || fail "hardening sysctls missing"

# usbguard: config present AND default-block policy
[ -f /etc/usbguard/usbguard-daemon.conf ] || fail "usbguard config missing"
grep -q '^ImplicitPolicyTarget=block' /etc/usbguard/usbguard-daemon.conf \
  || fail "usbguard ImplicitPolicyTarget is not block"

# firewalld: default-deny zone
grep -q '^DefaultZone=public' /etc/firewalld/firewalld.conf \
  || fail "firewalld not default-deny"

# sshd must be disabled or masked
systemctl is-enabled sshd >/dev/null 2>&1 \
  && ! systemctl is-enabled sshd 2>/dev/null | grep -q masked \
  && fail "sshd must be disabled/masked" || true

# baseline tree retained in image for auditability
[ -f /etc/velkycecok27/verify-baseline.sh ] || fail "baseline tree missing from /etc/velkycecok27"

echo "Baseline verification passed."
