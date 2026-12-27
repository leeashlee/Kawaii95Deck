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

A light Fedora 45 root for nibOS's slot B (`nibos-root-b`, p4), instead of Fedora + Phosh.
Same kernel, Falcon FIT and boot path as the Phosh build, so only the root partition changes.
nibOS on slot A is untouched and stays the fallback (hold A at power-on).

## What's in it

| | |
|---|---|
| Session | greetd logs the user straight into sway. No bars or borders; each app fills its screen. Top (DSI-2) is for content: video, web. Bottom (DSI-1, touch) is for the terminal and menus. |
| Buttons | `rgds-padmap`, as before: D-pad arrows, A Enter/click, B Esc, X Space, L1/R1 Tab, stick pointer. **Y** opens or closes the app menu (fuzzel), **Home** goes back to the custom Home (`shell/`) and leaves the app open (the app menu while Home isn't running), **hold B** (0.7 s) closes the app (a tap is Esc), **L2 / R2** move an app to the top / bottom screen, **Start** fullscreen (on Home: the Start menu), **Select** shows or hides the on-screen keyboard (wvkbd, built from source). sway starts Home at login through `rgds-home`, which opens it again after a crash (after 3 in a minute it opens a terminal instead). The themes (Dawn, Retro Girly, Moon) are in `shell/look.py`; Start → Theme changes them, and the choice is kept in `~/.config/rgds/theme`. The pixel fonts are in `files/usr/share/fonts/rgds` (SIL Open Font License); letters they lack are drawn in DejaVu. Home's own screens have their own keyboard (`shell/keyboard.py`): there **X** is Shift, **Y** a space, **B** deletes (held: goes back), **L1 / R1** move the cursor. The volume keys step by 5% and show a bar on the bottom screen (wob). |
| Status line | Bottom screen: Tailscale, Wi-Fi, battery, clock (`rgds-status`). |
| Server | `Server` tile: `mosh` into the server's `tmux` session over Tailscale (falls back to `ssh`). The server's Tailscale name is asked for once, then kept in `~/.config/rgds/server`. The server needs `mosh` installed. |
| Tailscale | `Tailscale login` tile: `tailscale up --qr --ssh`. Scan the QR code with your phone, once. Runs with `--netfilter-mode=off` because the kernel has no nftables. |
| Notes | `Notes` tile: one `age`-encrypted file per note in `/data/notes` (the card's data partition). After a restart it asks for the passphrase (no limit on tries); after that, and after sleep, 4 button presses open it, and 5 wrong combos in a row bring the passphrase back. The key is in `/data/notes/.key.age`, encrypted with the passphrase, so notes survive a reflash; **copy the whole folder, hidden files included, to back them up**. In between it waits in RAM, encrypted with the combo. Notes are decrypted to RAM to edit, never to the card, and save themselves every 5 seconds. `rgds-lock-notes.service` locks it just before sleep, so nothing shows on waking. Note names aren't encrypted. Home opens the shell's own Notes (`shell/notes.py`, with the encryption in `shell/vault.py`): the same files, passphrase and combo, saved 1.5 s after the last key, and locking also drops the note and the key from memory. The terminal one (`rgds-notes`) stays in the app menu until the new one has proved itself; only one of them can be open. A forgotten passphrase can't be recovered. |
| Video | `mpv` with RPM Fusion's full ffmpeg and `yt-dlp`. Software decoding, capped at 720p H.264 (`/etc/mpv/mpv.conf`). The shell's YouTube (`shell/youtube.py`): search and results below, the video on top; the picked video is looked up before A is pressed, and mpv waits between videos and is told what to do over its socket. `vo=gpu`, because gpu-next dropped 38 of 60 frames a second at 720p60. `Videos` tile (`rgds-videos`): search YouTube by name, open a link, or play what's in `/data/Videos`. Video opens on the top screen; hold B to stop it. yt-dlp stays loaded while `Videos` is open (loading it takes 4 s), and mpv asks for web video in 4 MB pieces, because YouTube slows whole-file requests to 7 kB/s. |
| Web | The shell's own browser: the page on the top screen (`shell/page.py`, WebKitGTK), its links as big buttons on the bottom one (`shell/web.py`). A page's scripts are off until they're turned on for that site, known ad servers are blocked, and nothing visited is kept. No sound or video in pages. It gets a fixed share of the memory, so a page that's too heavy closes and the rest goes on. Dillo stays for the lightest browsing. |
| Wi-Fi | At every boot, `rgds-wifi-import` adds the networks nibOS has saved (iwd's files on `nibos-state`, read-only), so a fresh flash is online at once; no password is in the image. Also `fedora-wifi.txt` on the NIBOS partition, or the `Wi-Fi` tile (`nmtui`). |
| Sound | Both sound drivers loaded at boot (`modules-load.d`; `modprobe.d/dist-alsa.conf` replaces a Fedora rule that needs `snd-seq`, which this kernel lacks), nibOS's WirePlumber rules (speakers the default), and a silent stream that keeps the speaker amps locked (`rgds-speakers-keepalive`, a user service). The amps use the maker's tuning (speaker protection on, higher gain) if `fedora-kernel/aw88166-official.bin` is there, copied from your own BananaOS or stock card; else nibOS's. That file isn't redistributable, so **keep images built with it private**. `rgds-volume` has a gentler curve than PipeWire's: 50% is 9 dB below full, not 18. `rgds-audio-switch` (a user service) sends the sound to the headphones while they're plugged in. They start at 20% at most each time. `files/usr/share/alsa/ucm2/Rockchip/rk817-sound/HiFi.conf` is Fedora's with one line added, which sets the headphone chip to full (it was stuck 20 dB down); an `alsa-ucm` update puts Fedora's back. |
| Sleep | Deep sleep (about 49 mA, nibOS's measurement). A tap of the power button or closing the lid sleeps; holding the power button 2 s powers off (`rgds-padmap`; logind handles the lid). The USB host controller hangs the kernel if it's suspended, so `system-sleep/rgds-unbind` unbinds it around sleep, as nibOS does. The screens go dark at once; the device itself is asleep about 2.5 s later, once NetworkManager lets go of Wi-Fi. Wi-Fi is back about 8 s after waking. |
| Data | NIBOS-DATA (exFAT) is mounted at `/data`, owned by the user. |
| Settings | `Settings` in the menu (`rgds-settings`, in the terminal until the shell has its own): volume and output, each screen's brightness, Wi-Fi, Tailscale, battery and battery protect, memory and storage, sleep, restart, power off, switch to nibOS. D-pad moves and changes, A selects, B quits; power actions need A twice. The `video` group may set brightness (`70-rgds-backlight.rules`), as on nibOS. |
| Left out | SELinux policy, firewalld (no nftables in the kernel), sssd, audit, fwupd, Flatpak, GNOME. |

One user (`USER_NAME` in `build-rootfs.sh`), SSH key only (`fedora-kernel/authorized_keys`, i.e. `~/.ssh/rgds_ed25519`), passwordless
sudo, no password (set one with `sudo passwd $USER` if you want the text login fallback to work).
Host name `rgds`, time zone Asia/Jerusalem. `dnf` won't install Fedora kernels (`excludepkgs=kernel*`).

## Build

On this Mac, with Docker running:

```bash
cyberdeck/build.sh
```

It writes `images/cyberdeck/cyberdeck-root.ext4.zst` (a 3 GiB ext4 image labelled `fedora-root`).
The kernel modules and `nibos-bootctl` are taken from `images/fedora/fedora-root.ext4.zst`, the
firmware from `fedora-kernel/firmware.tar`.

## Flash slot B from the Mac

This **replaces the Fedora + Phosh install** on slot B, home folder included. Copy anything you
want to keep off it first.

1. Put the card in the Mac. Find it with `diskutil list`: a ~62.5 GB disk whose partition 4 is a
   3.2 GB `Linux Filesystem` (below it's `disk8`; check yours).
2. Unmount it and write partition 4:

```bash
diskutil unmountDisk /dev/disk8
```

```bash
zstd -dc images/cyberdeck/cyberdeck-root.ext4.zst | sudo dd of=/dev/rdisk8s4 bs=4m
```

```bash
diskutil eject /dev/disk8
```

3. Put the card in TF1 and power on. Reflashing gives the handheld new SSH host keys, so the Mac warns once: `ssh-keygen -R 192.168.0.176`, then connect again.
   Then Slot B is already the default (the Phosh build was confirmed
   good), so it boots straight into sway. If it doesn't come up, hold A at power-on for nibOS.

If slot B was not the active slot, boot nibOS and run `sudo nibos-bootctl try B`;
`rgds-boot-good.service` confirms the slot about 20 s after the session starts.

## First boot checklist

- The top screen is the right way up (no transform: the 180 tried first came out upside down). If not,
  add `transform 180` to the `output DSI-2` line in `/etc/sway/config.d/50-rgds.conf`, then `swaymsg reload`.
- `Tailscale login` tile, then the `Server` tile.
- Play a YouTube link and a local file from `/data`; watch `top` for CPU use at 720p.
- `free -h` at idle, to compare with Phosh's ~718 MB.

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
