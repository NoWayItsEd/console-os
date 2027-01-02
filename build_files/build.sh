#!/bin/bash
# Turns the Bazzite base image into RefluxOS. Runs once, when GitHub builds the image.
set -ouex pipefail

# Everything this script changes gets one fixed date at the end (see the bottom),
# so that files whose content did not change are not downloaded again on update.
touch /tmp/.refluxos-build-start

# Copy everything in system_files/ onto the system. This includes the boot logo.
cp -avf "/ctx/system_files"/. /
# The copies keep the date of the moment GitHub fetched the repository, which
# differs on every build. Mark them as new so the fixed date at the end applies.
(cd /ctx/system_files && find . -mindepth 1 -print0) | (cd / && xargs -0 touch --no-dereference)
chmod 0755 /usr/lib/systemd/system-sleep/refluxos-resumed /usr/libexec/refluxos/* /usr/bin/refluxos-power-button /usr/bin/refluxos-guide-button

# The name shown in system information, the boot menu and on the network.
# NAME and ID stay as they are, because Bazzite's own tools look for them.
sed -i -e 's/^PRETTY_NAME=.*/PRETTY_NAME="RefluxOS"/' \
       -e 's/^ANSI_COLOR=.*/ANSI_COLOR="0;38;2;224;86;196"/' \
       -e 's/^DEFAULT_HOSTNAME=.*/DEFAULT_HOSTNAME="refluxos"/' \
       -e 's/^BOOTLOADER_NAME="Bazzite/BOOTLOADER_NAME="RefluxOS/' /usr/lib/os-release
if [[ -e /etc/system-release ]]; then
    sed -i --follow-symlinks 's/^Bazzite/RefluxOS/' /etc/system-release
fi

# Startup and sleep animations. To change them, replace the two files in
# system_files/usr/share/refluxos/animations/ (startup.webm and sleep.webm).
ANIMATIONS=/usr/share/refluxos/animations
install -Dm0644 "${ANIMATIONS}/startup.webm" /usr/share/ublue-os/bazzite/bazzite.webm
install -Dm0644 "${ANIMATIONS}/startup.webm" /usr/share/ublue-os/bazzite/bazzite-oled.webm
install -Dm0644 "${ANIMATIONS}/sleep.webm" /usr/share/ublue-os/bazzite/bazzite-suspend.webm
install -Dm0644 "${ANIMATIONS}/sleep.webm" /usr/share/ublue-os/bazzite/bazzite-suspend-oled.webm

# Adds the streaming apps to the console menu the first time each person signs in.
systemctl --global enable refluxos-animations.service

### RefluxOS Home: the home screen shown in front of Steam

# pygame draws the home screen. Use Fedora's package, or pip if it is missing.
# The packages are unpacked by hand instead of installed: a real install rewrites
# the 137 MB package database, which every update would then download again.
unpack_rpms() {
    local dir=/tmp/unpack-rpms
    rm -rf "${dir}" && mkdir -p "${dir}"
    dnf5 download --resolve --arch x86_64 --arch noarch --destdir "${dir}" "$@" || return 1
    rm -f "${dir}"/gnu-free-*          # fonts Home does not use; they would rebuild font caches
    ls -1 "${dir}"
    local rpm
    for rpm in "${dir}"/*.rpm; do
        rpm2cpio "${rpm}" | (cd / && cpio -idmu --quiet) || return 1
    done
    ldconfig
    rm -rf "${dir}"
}
python3 -B -c "import pygame" 2>/dev/null || unpack_rpms python3-pygame || dnf5 install -y python3-pygame || {
    dnf5 install -y python3-pip
    pip install --prefix=/usr pygame-ce
}
# xprop tells Home which app is on screen (used for the game launch screen).
command -v xprop || unpack_rpms xprop || echo "xprop is missing: launch screens fall back to a timer"
python3 -B -c "import pygame; from pygame._sdl2 import controller; print('pygame', pygame.version.ver)"

# The streaming tiles open StreamingServiceLauncher (an Electron build with
# Widevine), the same app Bazzite's own "get-media-app" uses.
SSL_DIR=/usr/share/refluxos/apps
SSL_REPO=aarron-lee/StreamingServiceLauncher
mkdir -p "${SSL_DIR}"
SSL_URL="$(curl -fsSL --retry 3 "https://api.github.com/repos/${SSL_REPO}/releases/latest" \
    | jq -r '.assets[] | select(.name | test(".*AppImage$")) | .browser_download_url' | head -n1 || true)"
if [[ -z "${SSL_URL}" ]]; then
    SSL_TAG="$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/${SSL_REPO}/releases/latest" | sed 's|.*/tag/||')"
    SSL_URL="https://github.com$(curl -fsSL "https://github.com/${SSL_REPO}/releases/expanded_assets/${SSL_TAG}" \
        | grep -o "/${SSL_REPO}/releases/download/[^\"]*AppImage" | head -n1)"
fi
curl -fsSL --retry 3 -o "${SSL_DIR}/StreamingServiceLauncher.AppImage" "${SSL_URL}"
[[ "$(stat -c %s "${SSL_DIR}/StreamingServiceLauncher.AppImage")" -gt 50000000 ]]
chmod 0755 "${SSL_DIR}/StreamingServiceLauncher.AppImage" /usr/bin/refluxos-home

systemctl --global enable refluxos-home-session.service
systemctl --global enable refluxos-guide-button.service
systemctl enable refluxos-home-shortcut.service
systemctl enable refluxos-update.path
systemctl enable refluxos-hide-boot-menu.service
systemctl enable refluxos-steam-port.service
systemctl --global enable refluxos-phone.service
systemctl enable refluxos-phone-port.path
systemctl enable refluxos-night-set.path
systemctl enable refluxos-night-after.service

# "My media" plays files with mpv, else ffplay, else the streaming apps' browser.
# This line only records in the build log which of them the image has.
echo "Media players in the image: $(command -v mpv ffplay ffmpeg | tr '\n' ' ')"

# Smaller updates: tell the tool that splits the image into download pieces
# (chunkah) which files are RefluxOS's own and change often, so that a change
# to them does not drag unrelated pieces along.
python3 -B - <<'PY' || true
import os
def mark(path, component, interval):
    try:
        os.setxattr(path, "user.component", component.encode())
        os.setxattr(path, "user.update-interval", interval.encode())
    except OSError as error:
        print("could not mark", path, error)
for folder, _, names in os.walk("/ctx/system_files"):
    for name in names:
        path = os.path.join(folder, name)[len("/ctx/system_files"):]
        if os.path.isfile(path) and not os.path.islink(path):
            mark(path, "refluxos", "daily")
mark("/usr/share/refluxos/apps/StreamingServiceLauncher.AppImage", "refluxos-apps", "monthly")
for name in ("bazzite.webm", "bazzite-oled.webm", "bazzite-suspend.webm", "bazzite-suspend-oled.webm"):
    mark("/usr/share/ublue-os/bazzite/" + name, "refluxos", "daily")
PY

# The boot logo lives inside the early-boot image, so that has to be rebuilt.
# This is the same command Bazzite uses for its own builds.
KERNELS=(/usr/lib/modules/*/initramfs.img)
if (( ${#KERNELS[@]} != 1 )) || [[ ! -f "${KERNELS[0]}" ]]; then
    echo "Expected exactly one kernel, found: ${KERNELS[*]}" >&2
    exit 1
fi
INITRAMFS="${KERNELS[0]}"
KERNEL_VERSION="$(basename "$(dirname "${INITRAMFS}")")"
DRACUT_NO_XATTR=1 /usr/bin/dracut \
    --no-hostonly \
    --kver "${KERNEL_VERSION}" \
    --reproducible \
    --add fido2 \
    -f "${INITRAMFS}"
chmod 0600 "${INITRAMFS}"

# Smaller updates, part two: leave no traces that differ from build to build.
rm -f /var/lib/dnf/repos/*/countme
find /usr /etc /opt -xdev -newer /tmp/.refluxos-build-start \
    -exec touch --no-dereference --date=@1767225600 {} + || true
