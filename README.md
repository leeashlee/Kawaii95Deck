# Kawaii95Deck

A cyberdeck for the Anbernic RG DS+: Fedora minimal + sway, with its own two-screen shell.

## Screenshots

Both screens, the top one above the bottom one.

| Moon | Dawn | Retro Girly |
|---|---|---|
| <img src="docs/screenshots/home-moon.png" alt="Home in the dark Moon theme: clock and Notes above, eight app tiles below" width="260"> | <img src="docs/screenshots/home-dawn.png" alt="Home in the cream Dawn theme" width="260"> | <img src="docs/screenshots/home-girly.png" alt="Home in the pink Retro Girly theme" width="260"> |

| Settings | Notes | YouTube |
|---|---|---|
| <img src="docs/screenshots/settings.png" alt="Settings: volume and brightness bars" width="260"> | <img src="docs/screenshots/notes.png" alt="Writing a note with the on-screen keyboard" width="260"> | <img src="docs/screenshots/youtube.png" alt="Searching YouTube with the on-screen keyboard" width="260"> |

It installs next to [nibOS](https://github.com/abradburne/nibos), on the card's second system slot.
nibOS stays on the first one, so you can always go back to it.

## What's in it

**Home** has a tile for each app, on both screens:

- **Notes**: encrypted notes. Unlock them with a passphrase, then with a quick four-button combo.
- **Web**: the page on the top screen, its links as big buttons on the bottom one. Ads are blocked
  and no history is kept.
- **YouTube**: search on the bottom screen, watch on the top one, up to 720p.
- **Videos**: plays the files you put in `Videos` on the card.
- **Server**: a terminal on your own server, over Tailscale (from the Y menu for now).
- **Terminal**: a plain shell.
- **Settings**: sound, brightness, Wi-Fi, Tailscale, battery and power.

A **lock screen** covers it all after a restart and after sleep. A passphrase opens it after a
restart, a quick four-button combo after sleep. The passphrase also opens your **encrypted files**: your home
folder and the Tailscale login.

There are three themes: Dawn, Retro Girly and Moon. Change them from the Start menu.

### Buttons

| Button | What it does |
|---|---|
| D-pad | Move |
| A | Select |
| B | Back; hold it to close the app |
| X | Space |
| Y | App menu |
| L1 / R1 | Previous / next field |
| L2 / R2 | Move the app to the top / bottom screen |
| Stick | Mouse pointer |
| Start | Start menu on Home; full screen in apps |
| Select | Show or hide the on-screen keyboard |
| Home | Back to Home, leaving the app open |
| Power | Tap to sleep; hold for 2 seconds to power off |

Home's own apps change a few of these.

### Good to know

- **A forgotten Notes passphrase can't be recovered.** To back your notes up, copy the whole `notes`
  folder from the card, hidden files included.
- **What's encrypted:** your home folder (SSH keys, settings, your server's name), the Tailscale login and
  your notes. Someone who takes the card out can't read those without your passphrase or recovery code.
- **What isn't:** the system itself, saved Wi-Fi passwords, logs, the names of your notes, and the rest of
  `/data`, such as videos. nibOS uses that space too.
- Someone who has the card for a while could change the system on it to catch your passphrase. If it was
  out of your hands, install again before you type it.
- It locks when it sleeps. Left on and awake, it stays open.
- `sudo` asks for the lock screen's passphrase. Settings, the Start menu and the Tailscale login work
  without it.
- You log in over SSH with your key; the passphrase doesn't work there. Tailscale SSH is on too, and your
  tailnet's rules decide who gets in with that, and whether as root.
- There is no firewall, because the kernel doesn't support one.

How each part works, and why: [docs/technical-notes.md](docs/technical-notes.md).

## Install

There's no ready-made image to download yet, so you build your own. There are four parts: get the
kernel from nibOS, choose your settings, build, and copy the result to the handheld.

### What you need

- An Anbernic RG DS+ running nibOS from a **downloaded nibOS image**
  ([how to install it](https://github.com/abradburne/nibos/blob/main/docs/install.md#writing-an-image)).
  A nibOS development card doesn't have the second slot. Set up Wi-Fi and an SSH key in its
  `provision.toml`, so that `ssh nibos@nibos.local` works.
- An **arm64** computer with Docker: an Apple silicon Mac, or arm64 Linux. An ordinary Intel or AMD
  PC would build an image the handheld can't run.
- The Arch Linux ARM build machine from step 0 of
  [nibOS's building guide](https://github.com/abradburne/nibos/blob/main/docs/building.md#0-one-time-setup).
  You can skip its stock firmware part.

### 1. Get the code

The build expects this repository in a folder called `cyberdeck`, inside a folder of its own:

```bash
mkdir kawaii95 && cd kawaii95
git clone https://github.com/leeashlee/Kawaii95Deck.git cyberdeck
git clone https://github.com/abradburne/nibos.git
mkdir -p fedora-kernel images/fedora
```

At the end of step 3 it looks like this:

```
kawaii95/
  cyberdeck/                            this repository
  nibos/                                nibOS's source
  fedora-kernel/authorized_keys         your SSH public key
  fedora-kernel/firmware.tar            Wi-Fi, Bluetooth and speaker files
  images/fedora/fedora-root.ext4.zst    the kernel's modules, and the tool that switches slots
  images/falcon-b.itb                   the kernel, for the second slot
```

### 2. Prepare the kernel

You do this once. Run it **in the Arch Linux ARM build machine**, from `kawaii95/nibos` (OrbStack
machines see your Mac's folders at the same paths).

First add what the encryption needs to nibOS's settings for the board, once:

```bash
cat ../cyberdeck/kernel/encryption.config >> boards/rg-ds-plus/kernel/rg-ds-plus.config
```

Build the kernel and nibOS's tools (this is the slow part):

```bash
bash kernel/build.sh
bash uboot/build.sh
(cd hw && PKGDEST="$PWD/out" BUILDDIR="$HOME/makepkg-build" makepkg -f --nodeps)
```

Check that the setting made it in. This must print `CONFIG_FS_ENCRYPTION=y`:

```bash
grep CONFIG_FS_ENCRYPTION= kernel/out/config
```

Pack the kernel to start from the second slot. nibOS's own kernel file won't do, because it starts a
nibOS program that isn't in this system.

```bash
. tools/lib.sh
gzip -dc kernel/out/Image.gz > /tmp/Image
python3 uboot/mkfalcon.py "$RKBIN/$SOC_RKBIN_BL31" /tmp/Image "kernel/out/$BOARD_DTB.dtb" \
    "root=PARTLABEL=nibos-root-b rootfstype=ext4 rootwait rw console=tty1 fbcon=font:TER16x32 watchdog.open_timeout=60 quiet loglevel=3" \
    ../images/falcon-b.itb --memory $BOARD_MEMORY
```

Pack the modules and the slot tool:

```bash
base=$(mktemp -d)
mkdir -p "$base/usr/local/bin"
tar -C "$base/usr" --zstd -xf kernel/out/modules.tar.zst
tar -C "$base" -xf "$(ls -t hw/out/nibos-hw-[0-9]*.pkg.tar.* | head -1)" usr/bin/nibos-bootctl
mv "$base/usr/bin/nibos-bootctl" "$base/usr/local/bin/"
mkfs.ext4 -q -d "$base" /tmp/base.ext4 1G
zstd -f /tmp/base.ext4 -o ../images/fedora/fedora-root.ext4.zst
```

Pack the firmware:

```bash
fw=$(mktemp -d)
python3 boards/rg-ds-plus/hw/aw88166-tuning.py "$fw/aw88166_acf.bin"
tar -cf ../fedora-kernel/firmware.tar -C "$fw" aw88166_acf.bin -C /usr/lib/firmware rtw88 rtl_bt
```

### 3. Choose your settings

Back on your computer, in `kawaii95`:

1. Copy your SSH **public** key. It's the only way to log in over SSH.

   ```bash
   cp ~/.ssh/id_ed25519.pub fedora-kernel/authorized_keys
   ```

2. In `cyberdeck/build-rootfs.sh`, set `USER_NAME` and `TZ_NAME` (your time zone, such as
   `Europe/London`).
3. In `cyberdeck/files/etc/greetd/config.toml`, set `user` under `[initial_session]` to the same
   name as `USER_NAME`. If they differ, the handheld won't log in to Home.

### 4. Build

With Docker running, in `kawaii95`:

```bash
cyberdeck/build.sh
```

The result is `images/cyberdeck/cyberdeck-root.ext4.zst`. The icons, stickers and wallpapers aren't
in this repository ([why](#credits-and-licences)), so the shell shows empty boxes in their place.

### 5. Copy it to the handheld

> [!WARNING]
> This erases everything in the second slot (`nibos-root-b`), including an older Kawaii95Deck and its
> home folder. nibOS, and the games, notes and videos on the card's data partition, aren't touched.

Start the handheld in nibOS, then copy both files to the card:

```bash
scp images/falcon-b.itb images/cyberdeck/cyberdeck-root.ext4.zst nibos@nibos.local:/mnt/roms/
ssh nibos@nibos.local
```

Now **on the handheld**, check which slot is running:

```bash
grep -o 'nibos-root-[ab]' /proc/cmdline
```

It must say `nibos-root-a`. If it says `nibos-root-b`, a nibOS update has moved nibOS to the second
slot. Stop here: run `sudo nibos-bootctl rollback`, restart, and check again.

Write the system and its kernel to the second slot:

```bash
zstd -dc /mnt/roms/cyberdeck-root.ext4.zst | sudo dd of=/dev/disk/by-partlabel/nibos-root-b bs=4M conv=fsync
sudo nibos-bootctl write-fit B /mnt/roms/falcon-b.itb
```

Then start it:

```bash
sudo nibos-bootctl status    # if it says "no boot control block", run: sudo nibos-bootctl init
sudo nibos-bootctl try B
sudo reboot
```

### 6. First start

The lock screen asks you to choose a passphrase and a four-button combo. The passphrase is also what `sudo`
asks for. Change them later with **Change lock** in the Y menu.

It then shows your **recovery code**, once, before Home opens. Write it down and keep it away from the handheld: if you forget
the passphrase, it's the only other way to your files. If it says that the kernel can't encrypt your files
instead, everything works, but they aren't encrypted. To change that, build the kernel as in step 2 and
install again.

Wi-Fi networks saved in nibOS are added by themselves; you can add others in Settings → Network. The
address for SSH is there too:

```bash
ssh your-user-name@the-address
```

About 20 seconds after the handheld has started, the slot is marked as working and starts every time.
You can delete the two files you copied from `/data`.

### Going back, updating and problems

- **It doesn't start:** after three failed starts the handheld goes back to nibOS by itself. You can
  also hold **A** while powering on, which starts nibOS that one time.
- **Go back to nibOS:** Start → Switch to nibOS. To return, run `sudo nibos-bootctl try B` in nibOS
  and restart.
- **The lock screen can't start:** log in over SSH from your computer and run `journalctl -t sway` to see
  why. If you never got to choose a passphrase, `sudo -n rgds-root password` gives `sudo` its password.
- **Over SSH your home folder looks empty, and Tailscale is off:** that's how it is after a restart, until the
  passphrase is typed on the handheld. `sudo -n rgds-root files open` opens your files from SSH instead; log
  in again to see them.
- **You lost the recovery code:** `sudo -n rgds-root files new-code` in the terminal makes a new one.
- **You forgot the passphrase:** type the recovery code in its place, and choose a new passphrase. Without
  either, your files are lost: install again.

  If your files aren't encrypted, there's no code. Start nibOS (hold **A** while powering on) and run this
  there, with your own user name. The next start asks you to choose a new passphrase:

  ```bash
  name=your-user-name
  sudo mount /dev/disk/by-partlabel/nibos-root-b /mnt
  sudo rm "/mnt/home/$name/.config/rgds/lock.json"
  sudo sed -i "s/^$name:[^:]*:/$name:!:/" /mnt/etc/shadow
  sudo umount /mnt
  ```

- **Update Kawaii95Deck:** get the new code, build again, switch to nibOS and repeat step 5. You only
  need `write-fit` again if you rebuilt the kernel.
- **Don't update nibOS from inside nibOS** while you want to keep this: its updates are written to
  the slot that isn't running, which is this one.
- **SSH says the host key changed:** that's normal after installing again. Run
  `ssh-keygen -R the-address`.
- **The top screen is upside down:** add `transform 180` to the `output DSI-2` line in
  `/etc/sway/config.d/50-rgds.conf`, then restart.

## Next

1. A Jellyfin client, as a list like `Videos`, playing in mpv.
2. The custom shell: a gamepad launcher using both screens, in place of fuzzel.

## Credits and licences

Copyright (C) 2026 Noel Tugy. This project is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by the Free Software Foundation,
either version 3 of the License, or (at your option) any later version. It comes with no warranty.
The full text is in [LICENSE](LICENSE). The parts from others that keep their own licence are below.

This runs on [nibOS](https://github.com/abradburne/nibos) by abradburne: its kernel, boot path and
`nibos-bootctl` (none of them in this repository), and much of what it worked out about the RG DS+.
These files are copied or adapted from nibOS, which has the same licence:

| File | From nibOS |
|---|---|
| `files/usr/lib/nibos/board.conf` | Copied |
| `files/etc/systemd/system.conf.d/50-nibos-watchdog.conf` | Copied |
| `files/usr/lib/systemd/system-sleep/rgds-unbind` | Adapted from `nibos-unbind` |
| `files/usr/share/wireplumber/wireplumber.conf.d/50-rgds.conf` | Adapted from `50-nibos.conf` |
| `files/etc/systemd/logind.conf.d/50-rgds.conf` | Adapted from `50-nibos.conf` |
| `files/etc/systemd/sleep.conf.d/50-rgds.conf` | Adapted from `50-nibos.conf` |
| `files/etc/systemd/user/rgds-speakers-keepalive.service` | Adapted from `nibos-audio.service` |

Also from others:

- `files/usr/share/alsa/ucm2/Rockchip/rk817-sound/HiFi.conf`: from
  [alsa-ucm-conf](https://github.com/alsa-project/alsa-ucm-conf), with one line added
  ([LICENSES/alsa-ucm-conf.txt](LICENSES/alsa-ucm-conf.txt)).
- The fonts in `files/usr/share/fonts/rgds`: SIL Open Font License, texts next to them.

The art in the screenshots belongs to its artists and isn't under the GPL. The icons and the wallpaper
are from [Retro Girly](https://www.etsy.com/uk/listing/4599571159/retro-girly-desktop-icons-150-png),
the stickers from [PIXEL ICONS](https://www.etsy.com/uk/listing/4445796244/pixel-icon-set-cute-kawaii-pixel-art).

Not included, because they can't be shared as files: the icon, sticker and wallpaper art, and the
amp maker's tuning. The shell works without the pictures.
