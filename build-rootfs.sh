#!/bin/sh
# Runs inside the fedora:45 container (see build.sh). /src is the project folder, read-only;
# /out is where the image goes.
set -eu
REL=45
R=/build/root
IMG=/build/root.ext4
SIZE=3G                     # nibos-root-b is 3 GiB
USER_NAME=ashlee
TZ_NAME=Asia/Jerusalem
HOST_NAME=rgds
WVKBD_URL=https://github.com/jjsullivan5196/wvkbd

say() { printf '\n== %s\n' "$*"; }
dnfr() { dnf5 -y -q --installroot="$R" --use-host-config --releasever=$REL \
              --setopt=install_weak_deps=False "$@"; }

say "Build tools and repositories (RPM Fusion free, Tailscale)"
dnf5 -y -q install e2fsprogs zstd git gcc make pkgconf-pkg-config \
    wayland-devel wayland-protocols-devel cairo-devel pango-devel libxkbcommon-devel \
    "https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$REL.noarch.rpm"
curl -fsSL https://pkgs.tailscale.com/stable/fedora/tailscale.repo -o /etc/yum.repos.d/tailscale.repo

say "Packages"
mkdir -p "$R"
pkgs=$(sed 's/#.*//' /src/cyberdeck/packages.txt | tr -s ' \n' ' ')
# shellcheck disable=SC2086
dnfr install $pkgs rpmfusion-free-release
# Full codecs (H.264, HEVC...) from RPM Fusion in place of Fedora's ffmpeg-free libraries.
dnfr install --allowerasing ffmpeg-libs
rpm --root "$R" -q ffmpeg-libs mpv sway tailscale

say "wvkbd (on-screen keyboard; not packaged for Fedora $REL)"
tag=$(git -c versionsort.suffix=- ls-remote --tags --sort=-v:refname "$WVKBD_URL" \
      | sed -n 's|.*refs/tags/\([^^]*\)$|\1|p' | head -1)
git clone -q --depth 1 --branch "$tag" "$WVKBD_URL" /build/wvkbd
make -C /build/wvkbd -s wvkbd-mobintl
install -m 0755 /build/wvkbd/wvkbd-mobintl "$R/usr/local/bin/wvkbd-mobintl"
echo "wvkbd $tag"

say "Kernel modules, nibos-bootctl and firmware from the earlier Fedora build"
mkdir -p /build/old
zstd -d -q -f /src/images/fedora/fedora-root.ext4.zst -o /build/old.ext4
mount -o loop,ro /build/old.ext4 /build/old
cp -a /build/old/usr/lib/modules/. "$R/usr/lib/modules/"
install -m 0755 /build/old/usr/local/bin/nibos-bootctl "$R/usr/local/bin/nibos-bootctl"
umount /build/old
mkdir -p "$R/usr/lib/firmware"
tar -xf /src/fedora-kernel/firmware.tar -C "$R/usr/lib/firmware"
# The speaker amps' tuning: firmware.tar has nibOS's (quiet, no speaker protection in the DSP).
# The maker's (Awinic's), copied from your own BananaOS or stock card, is used instead if it's
# here. It isn't redistributable: keep it, and images built with it, private.
mv "$R/usr/lib/firmware/aw88166_acf.bin" "$R/usr/lib/firmware/aw88166-nibos.bin"
if [ -f /src/fedora-kernel/aw88166-official.bin ]; then
    install -m 0644 /src/fedora-kernel/aw88166-official.bin "$R/usr/lib/firmware/aw88166_acf.bin"
else
    cp "$R/usr/lib/firmware/aw88166-nibos.bin" "$R/usr/lib/firmware/aw88166_acf.bin"
fi
kver=$(ls "$R/usr/lib/modules")
chroot "$R" depmod "$kver"

say "Overlay files"
cp -R --no-preserve=ownership /src/cyberdeck/files/. "$R/"
chmod 0755 "$R"/usr/local/bin/*
# Home and its programs.
install -d "$R/usr/local/lib/rgds-shell"
install -m 0644 /src/cyberdeck/shell/*.py "$R/usr/local/lib/rgds-shell/"
if [ -d /src/cyberdeck/shell/icons ]; then                 # the art isn't in git (make-icons.py)
    install -d "$R/usr/local/lib/rgds-shell/icons"
    install -m 0644 /src/cyberdeck/shell/icons/*.bgra "$R/usr/local/lib/rgds-shell/icons/"
else
    echo "No shell/icons: the shell will show empty boxes for them."
fi
for f in lock home notes youtube web page; do chmod 0755 "$R/usr/local/lib/rgds-shell/$f.py"; done
for f in "$R"/usr/local/lib/rgds-shell/*.py; do          # ready-made bytecode: it starts sooner
    chroot "$R" python3 -m py_compile "${f#"$R"}"
done
chroot "$R" python3 -c 'import ctypes; [ctypes.CDLL(l) for l in ("libSDL2-2.0.so.0", "libSDL2_ttf-2.0.so.0", "libwayland-client.so.0")]'
chmod 0440 "$R/etc/sudoers.d/10-rgds"
chroot "$R" visudo -cq                                    # a mistake in it would lock sudo up

say "System settings"
echo "$HOST_NAME" > "$R/etc/hostname"
ln -sf "../usr/share/zoneinfo/$TZ_NAME" "$R/etc/localtime"
echo "LANG=en_US.UTF-8" > "$R/etc/locale.conf"
cat > "$R/etc/fstab" <<'EOF'
# The root filesystem is labelled fedora-root when the image is made (nibos-root-b, p4).
LABEL=fedora-root  /      ext4   defaults,noatime  0 1
# The card's data partition: videos, notes, downloads. Owned by ashlee.
LABEL=NIBOS-DATA   /data  exfat  defaults,nofail,noatime,uid=1000,gid=1000,umask=022,x-systemd.device-timeout=5s  0 0
EOF
mkdir -p "$R/data"
install -d -m 0755 "$R/var/lib/rgds"                      # the encrypted folder's place (shell/safe.py)
# The kernel is nibos's, not Fedora's: keep dnf from installing one.
mkdir -p "$R/etc/dnf"
printf '[main]\nexcludepkgs=kernel*\ninstall_weak_deps=False\n' > "$R/etc/dnf/dnf.conf"
install -m 0644 /etc/yum.repos.d/tailscale.repo "$R/etc/yum.repos.d/tailscale.repo"

say "The user"
chroot "$R" useradd -m -u 1000 -G wheel,video,input,audio -c "RG DS+ user" "$USER_NAME"
# No password yet: the lock screen sets it at the first start, for sudo (rgds-root password).
# SSH takes keys only (sshd_config.d/10-rgds.conf).
chroot "$R" passwd -q -l "$USER_NAME"
install -d -m 0700 -o 1000 -g 1000 "$R/home/$USER_NAME/.ssh"
install -m 0600 -o 1000 -g 1000 /src/fedora-kernel/authorized_keys "$R/home/$USER_NAME/.ssh/authorized_keys"

say "Services"
chroot "$R" systemctl -q enable greetd rgds-lock-notes rgds-lock-screen NetworkManager sshd rgds-tailscale systemd-resolved \
    rgds-padmap rgds-wifi-import rgds-boot-good
chroot "$R" systemctl -q set-default graphical.target
chroot "$R" systemctl --global -q enable rgds-speakers-keepalive rgds-audio-switch
# Not needed here, and each one costs RAM or boot time on 1 GB.
chroot "$R" systemctl -q disable systemd-homed systemd-homed-activate systemd-userdbd.socket \
    NetworkManager-wait-online 2>/dev/null || true
chroot "$R" systemctl -q mask dnf-makecache.timer systemd-homed
ln -sf ../run/systemd/resolve/stub-resolv.conf "$R/etc/resolv.conf"
chroot "$R" systemd-hwdb update 2>/dev/null || echo "hwdb: left to systemd-hwdb-update.service at first boot"

say "Clean up"
dnf5 -q --installroot="$R" clean all
rm -rf "$R/var/cache/dnf"/* "$R/var/log/dnf"* "$R/tmp"/*
du -sh "$R"
rpm --root "$R" -qa | wc -l | sed 's/$/ packages/'

say "Image"
rm -f "$IMG"
mkfs.ext4 -q -O encrypt -L fedora-root -d "$R" "$IMG" "$SIZE"
e2fsck -fn "$IMG" >/dev/null
zstd -q -T0 -10 -f "$IMG" -o /out/cyberdeck-root.ext4.zst
(cd /out && sha256sum cyberdeck-root.ext4.zst > SHA256SUMS)
ls -la /out
