# Anaconda interactive defaults for VelkyCecok27 installs.
# Installed into the live image at /usr/share/anaconda/interactive-defaults.ks
# (see velkycecok27.ks %post). This makes ENCRYPTED BTRFS the guided default so every
# normal install starts from full-disk LUKS2; the user must set the passphrase
# in the UI. Deliberately disabling encryption in the UI is possible and is
# recorded as an explicit downgrade (see docs/security-baseline.md B1).
lang en_US.UTF-8
keyboard us
timezone UTC
selinux --enforcing
bootloader --timeout=5
autopart --type=btrfs --encrypted --luks-version=luks2
reboot
