#!/bin/sh
# Build the cyberdeck root (Fedora minimal + sway) for the RG DS+'s slot B, on this Mac.
#
#   cyberdeck/build.sh
#
# Runs build-rootfs.sh in a privileged Fedora 45 container: native aarch64 on an ARM Mac, so no
# emulation. Needs Docker (Docker Desktop, OrbStack or colima). Writes
# images/cyberdeck/cyberdeck-root.ext4.zst and its SHA256SUMS.
#
# The kernel modules, nibos-bootctl and the board's firmware come from the earlier Fedora build
# (images/fedora/fedora-root.ext4.zst and fedora-kernel/firmware.tar), so slot B's existing
# Falcon FIT (the same 7.3.6-nibos kernel) boots this root unchanged.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
top=$(dirname "$here")
mkdir -p "$top/images/cyberdeck"
exec docker run --rm --privileged \
    -v "$top:/src:ro" \
    -v "$top/images/cyberdeck:/out" \
    fedora:45 /bin/sh -c 'cp /src/cyberdeck/build-rootfs.sh /tmp/build.sh && exec /bin/sh /tmp/build.sh'
