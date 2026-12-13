# VelkyCecok27 kickstart — Fedora base, KDE Plasma, security-first defaults
# Consumed by livemedia-creator (see build/build-iso.sh and docs/build.md).
#
# Path wiring (must match build-iso.sh):
#   build host: repo mounted read-only at /velkycecok27
#   %post --nochroot: copy /velkycecok27/build/config into $INSTALL_ROOT/etc/velkycecok27
#   chrooted %post: apply from /etc/velkycecok27, then run /etc/velkycecok27/verify-baseline.sh

lang en_US.UTF-8
keyboard us
timezone UTC
selinux --enforcing

bootloader --timeout=5 --location=mbr

# NOTE: full-disk LUKS2 is chosen in the Anaconda guided flow; the live image
# itself is not encrypted (read-only media).

%packages
@kde-desktop
# --- explicitly excluded bloat ---
-kdeapps
-kdegames
-abiword
-gnumeric
-gimp
-audacity
-hplip
-xsane
-abrt*
-gnome-*          # avoid mixed-DE remnants; Plasma is the single DE

# --- security baseline tools (required) ---
usbguard
firewalld
policycoreutils
setools-console
tpm2-tools
tpm2-tss
cryptsetup
sbctl
audit

# --- our stack ---
flatpak
flatseal
fwupd
power-profiles-daemon
btrfs-progs
snapper
chrony

# --- gaming layer (Phase 5 flag; keep out of v1 image size budget) ---
# steam
# gamescope
# mangohud

# --- deliberately absent: compilers, header packages, debug tools ---
%end

services --disabled=sshd,abrtd

%post --nochroot --erroronfail
set -e
# Bring the config tree into the image before chrooted %post runs
INSTALL_ROOT="${INSTALL_ROOT:-/mnt/sysimage}"
mkdir -p "$INSTALL_ROOT/etc/velkycecok27"
cp -a /velkycecok27/build/config/. "$INSTALL_ROOT/etc/velkycecok27/"
%end

%post --erroronfail
set -e

# --- apply VelkyCecok27 config tree (already staged at /etc/velkycecok27) ---
cp -a /etc/velkycecok27/sysctl.d/*.conf /etc/sysctl.d/
cp -a /etc/velkycecok27/dnf/dnf.conf /etc/dnf/dnf.conf
cp -a /etc/velkycecok27/firewalld/* /etc/firewalld/ 2>/dev/null || true
cp -a /etc/velkycecok27/usbguard/* /etc/usbguard/ 2>/dev/null || true

# --- installer defaults: encrypted BTRFS is the guided default for installs ---
mkdir -p /usr/share/anaconda
cp -a /etc/velkycecok27/interactive-defaults.ks /usr/share/anaconda/interactive-defaults.ks

# --- first-boot service: USBGuard policy generation + TPM enrollment offer ---
install -m 0755 /etc/velkycecok27/firstboot/velkycecok27-firstboot /usr/local/bin/velkycecok27-firstboot
install -m 0644 /etc/velkycecok27/firstboot/velkycecok27-firstboot.service \
  /etc/systemd/system/velkycecok27-firstboot.service
systemctl enable velkycecok27-firstboot.service

# --- telemetry / phone-home hardening ---
systemctl disable abrtd 2>/dev/null || true
systemctl mask abrtd 2>/dev/null || true
systemctl disable sshd 2>/dev/null || true
systemctl mask sshd 2>/dev/null || true

# --- Flatpak: flathub remote present, apps remain user-installed ---
flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo || true

# --- snapshot safety net ---
systemctl enable snapper-timer.timer 2>/dev/null || true

# --- build-time baseline verification: fails the image build on violation ---
bash /etc/velkycecok27/verify-baseline.sh

# --- installer default must be staged ---
[ -f /usr/share/anaconda/interactive-defaults.ks ] || {
  echo 'BASELINE FAIL: interactive-defaults.ks not staged' >&2
  exit 1
}

# --- first-boot service must be installed and enabled ---
[ -x /usr/local/bin/velkycecok27-firstboot ] && systemctl is-enabled velkycecok27-firstboot.service >/dev/null || {
  echo 'BASELINE FAIL: first-boot service missing or not enabled' >&2
  exit 1
}

%end

reboot
