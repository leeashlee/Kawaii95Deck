# Technical notes

How the parts work, and why they're made this way. For what Kawaii95Deck does and how to install it,
see the [README](../README.md).

## Session

- greetd logs the user straight into sway. No bars or borders; each app fills its screen.
- The top screen (DSI-2) is for content: video, web. The bottom one (DSI-1, touch) is for the
  terminal and menus.
- sway starts the lock screen at login through `rgds-lock`, which then starts Home behind it through
  `rgds-home`. That opens Home again after a crash; after 3 crashes in a minute it opens a terminal
  instead.
- The status line on the bottom screen (`rgds-status`): Tailscale, Wi-Fi, battery, clock.

## Lock screen

- `shell/lock.py` asks sway for a session lock (`ext-session-lock`). sway shows nothing else and gives
  nothing else a button until the lock says so. If the lock crashes, the screens stay locked (plain
  red), and `rgds-lock` starts it again.
- It always starts locked. Until the first lock is up, sway has no shortcuts and Home hasn't started, so
  a lock that can't start leaves no way past it but SSH.
- `rgds-lock-screen.service` locks before sleep and waits until it's done.
- After a restart it asks for the passphrase, with no limit on tries; after sleep for 4 button presses. 5
  wrong combos in a row bring the passphrase back.
- `~/.config/rgds/lock.json` has the combo, encrypted with the passphrase. While the handheld is on, a hash
  of the combo is in RAM. It's separate from Notes' passphrase and combo.
- Home starts once the first passphrase has opened the user's files, because it reads its settings there.
- The volume and brightness keys work while it's locked.

## Encryption

- ext4 encrypts one folder, `/var/lib/rgds/safe` (fscrypt, AES-256). It has the user's home and
  `/var/lib/tailscale`. The code is `shell/safe.py`, which the lock screen runs through `rgds-root`.
- The key is random. It's in `/var/lib/rgds/safe.json` twice, encrypted with the passphrase and with the
  recovery code (scrypt, 64 MB a guess). The hash of `sudo`'s password costs as much to guess.
- The whole system isn't encrypted, because then something would have to ask for the passphrase before it
  starts: nibOS's kernel starts without an initramfs, straight from the partition.
- Before the passphrase, the user has the home that came with the image. sway, PipeWire and SSH start there.
  Opening the safe mounts the real home and the Tailscale login over them, then starts `tailscaled` and Home.
  sway itself stays in the old folder, so it starts apps with `env -C ~`.
- The first home stays mounted at `/var/lib/rgds/front`. The SSH keys that may log in are copied there when
  the safe opens and each time the list changes (`rgds-keys`), and the theme when it changes, so both are
  right after a restart. A key you take out can't log in any more, locked or not.
- The key stays in the kernel's memory until the handheld turns off, also during sleep.
- It needs `CONFIG_FS_ENCRYPTION` (`kernel/encryption.config`), which nibOS's kernel leaves out, and the
  `encrypt` feature on the root file system, which older kernels here mount all the same.
- Without them, the lock screen makes `/var/lib/rgds/plain` at the first start and nothing is encrypted. That
  stays so with a newer kernel: files written in the open can't be taken back, so encryption starts with a
  fresh install.

## sudo

- `sudo` asks for the user's password. The lock screen sets it to its passphrase at the first start and
  changes it along with it. If you change it with `passwd`, the two go their own ways, and the lock says so
  when you next change its passphrase.
- `rgds-root` is the one program `sudo` runs without asking (`sudoers.d/10-rgds`). Settings, the Start menu
  and the Tailscale login use it. It takes a fixed list of requests: restart, power off, switch to nibOS,
  battery protect, Wi-Fi, Tailscale, the password and the encrypted files (which need the passphrase). To let the shell do
  something new as root, add it there.
- Until a password is set, any program of the user's can set the first one.
- SSH takes keys only (`sshd_config.d/10-rgds.conf`), so the password isn't a way in from the network.

## Buttons and keyboards

- `rgds-padmap` turns the buttons into keys and the stick into a pointer.
- **Y** opens the app menu (fuzzel). **Home** opens it too while Home isn't running.
- Holding **B** for 0.7 s closes the app; a tap is Esc.
- **Select** shows the on-screen keyboard, wvkbd, which is built from source.
- Home's own screens have their own keyboard (`shell/keyboard.py`). There **X** is Shift, **Y** a
  space, **B** deletes (held: goes back), and **L1 / R1** move the cursor.

## Look

- The themes (Dawn, Retro Girly, Moon) are in `shell/look.py`. The choice is kept in
  `~/.config/rgds/theme`.
- The pixel fonts are in `files/usr/share/fonts/rgds`. Letters they lack are drawn in DejaVu.

## Notes

- One `age`-encrypted file per note, in `/data/notes` on the card's data partition. The names aren't
  encrypted.
- After a restart it asks for the passphrase, with no limit on tries. After that, and after sleep, 4
  button presses open it. 5 wrong combos in a row bring the passphrase back.
- The key is in `/data/notes/.key.age`, encrypted with the passphrase, so notes survive a reflash. In
  between it waits in RAM, encrypted with the combo.
- Notes are decrypted to RAM, never to the card. They're saved 1.5 s after the last key.
- `rgds-lock-notes.service` locks Notes just before sleep, so nothing shows on waking. Locking also
  drops the note and the key from memory.
- The app is `shell/notes.py`, with the encryption in `shell/vault.py`. The older terminal one
  (`rgds-notes`) uses the same files, passphrase and combo, and saves every 5 s. Only one of them can
  be open.

## Video

- `mpv` with RPM Fusion's full ffmpeg, and `yt-dlp`. Decoding is in software, capped at 720p H.264
  (`/etc/mpv/mpv.conf`).
- `vo=gpu`, because gpu-next dropped 38 of 60 frames a second at 720p60.
- YouTube (`shell/youtube.py`) looks the picked video up before A is pressed. mpv waits between
  videos and is told what to do over its socket.
- Videos (`rgds-videos`) searches YouTube by name, opens a link, or plays what's in `/data/Videos`.
  yt-dlp stays loaded while it's open, because loading it takes 4 s.
- mpv asks for web video in 4 MB pieces, because YouTube slows whole-file requests to 7 kB/s.

## Web

- The page is `shell/page.py` (WebKitGTK), the links `shell/web.py`.
- A page's scripts are off until they're turned on for that site, known ad servers are blocked, and
  nothing visited is kept. There's no sound or video in pages.
- It gets a fixed share of the memory, so a page that's too heavy closes and the rest goes on.
- Dillo stays for the lightest browsing.

## Network

- **Wi-Fi:** at every boot, `rgds-wifi-import` adds the networks nibOS has saved (iwd's files on
  `nibos-state`, read-only). No password is in the image. It also reads `fedora-wifi.txt` on the NIBOS
  partition (two lines, `ssid=` and `password=`), then deletes it.
- **Tailscale:** `tailscale up --qr --ssh`; scan the QR code with your phone, once. It runs with
  `--netfilter-mode=off` because the kernel has no nftables.
- **Server:** `mosh` into the server's `tmux` session over Tailscale, or `ssh` if that fails. The
  server's Tailscale name is asked for once, then kept in `~/.config/rgds/server`. The server needs
  `mosh` installed.

## Sound

- Both sound drivers are loaded at boot (`modules-load.d`). `modprobe.d/dist-alsa.conf` replaces a
  Fedora rule that needs `snd-seq`, which this kernel lacks.
- The WirePlumber rules are nibOS's, with the speakers as the default. A silent stream keeps the
  speaker amps locked (`rgds-speakers-keepalive`, a user service).
- The amps use nibOS's tuning. If `fedora-kernel/aw88166-official.bin` is there at build time, copied
  from your own stock card, they use the maker's instead: speaker protection on, higher gain. That
  file can't be redistributed, so **keep images built with it private**.
- `rgds-volume` has a gentler curve than PipeWire's: 50% is 9 dB below full, not 18. The volume keys
  step by 5% and show a bar on the bottom screen (wob).
- `rgds-audio-switch` (a user service) sends the sound to the headphones while they're plugged in.
  They start at 20% at most each time.
- `HiFi.conf` in `files/usr/share/alsa/ucm2/Rockchip/rk817-sound` is Fedora's with one line added,
  which sets the headphone chip to full (it was stuck 20 dB down). An `alsa-ucm` update puts Fedora's
  back.

## Sleep

- Deep sleep takes about 49 mA (nibOS's measurement).
- `rgds-padmap` handles the power button, logind the lid.
- The USB host controller hangs the kernel if it's suspended, so `system-sleep/rgds-unbind` unbinds it
  around sleep, as nibOS does.
- The screens go dark at once. The device itself is asleep about 2.5 s later, once NetworkManager lets
  go of Wi-Fi. Wi-Fi is back about 8 s after waking.

## System

- NIBOS-DATA (exFAT) is mounted at `/data`, owned by the user.
- The `video` group may set the brightness (`70-rgds-backlight.rules`), as on nibOS.
- The host name is `rgds` (`HOST_NAME` in `build-rootfs.sh`). The text login takes the
  same password as `sudo`.
- The kernel is nibOS's: `dnf` won't install Fedora's (`excludepkgs=kernel*`).
- `rgds-boot-good.service` marks the slot as good about 20 s after the session starts.
- Left out: SELinux policy, firewalld (no nftables in the kernel), sssd, audit, fwupd, Flatpak, GNOME.
