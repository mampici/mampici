# AegisOS kickstart — Fedora base, KDE Plasma, security-first defaults
# Used by livemedia-creator in the build container. See docs/build.md.

lang en_US.UTF-8
keyboard us
timezone UTC
selinux --enforcing

bootloader --timeout=5 --location=mbr

# NOTE: full-disk LUKS2 is chosen in Anaconda guided flow; kickstart for the
# live image itself does not encrypt (live media is read-only).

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

# --- gaming layer (Phase 3 flag; keep out of v1 image size budget) ---
# steam
# gamescope
# mangohud

# --- deliberately absent: compilers, header packages, debug tools ---
%end

%post --erroronfail
set -e

# --- apply AegisOS config tree ---
cp -a /aegis-config/sysctl.d/*.conf /etc/sysctl.d/
cp -a /aegis-config/dnf/dnf.conf /etc/dnf/dnf.conf
cp -a /aegis-config/firewalld/* /etc/firewalld/ 2>/dev/null || true
cp -a /aegis-config/usbguard/* /etc/usbguard/ 2>/dev/null || true

# --- telemetry / phone-home hardening ---
systemctl disable abrtd 2>/dev/null || true
systemctl mask abrtd 2>/dev/null || true
systemctl disable sshd
systemctl mask sshd

# --- userspace sandbox note: keep userns for browsers/flatpak (see baseline M5) ---
# kernel.unprivileged_userns_clone stays default; compensated by SELinux enforcing.

# --- Flatpak: flathub remote present but apps user-installed ---
flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo || true

# --- snapshot safety net ---
systemctl enable snapper-timer.timer || true

# --- no private keys ever in the image ---
if find / -name '*.key' -path '*aegis*' 2>/dev/null | grep -q .; then
  echo 'FATAL: private key material found in image' >&2
  exit 1
fi

%end

%post --nochroot
set -e
# build-time baseline verification hook (fails build on violation)
if [ -x /aegis-config/verify-baseline.sh ]; then
  /aegis-config/verify-baseline.sh || exit 1
fi
%end

reboot
