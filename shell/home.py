#!/usr/bin/python3 -I
"""Home, on both screens, in the Kawaii 95 look (look.py).

The D-pad or a tap picks a tile, and the top screen previews it. A, or a tap on the picked tile,
opens it; closing the app brings Home back (sway.py), and so does the Home button, which leaves the
app open. Home itself doesn't close with B. The Start button, or a tap on Start, opens the Start
menu, with the theme switch on top. Settings (settings.py) is a screen of Home. Positions are
the mockup's, in real pixels.
RGDS_HOME_TEST=1 in the environment: the Start menu says what it would do, and doesn't do it.
"""
import os, socket, subprocess, sys, threading, time
BORN = time.monotonic()
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import dress, sdl
from look import *
from settings import Settings
from sway import Sway

TILES = [
    ("Notes", "Your encrypted notes.", "4 presses open them."),
    ("Web", "The page up here, its links below.", "Needs Wi-Fi."),
    ("YouTube", "Search below, watch up here.", "Plays up to 720p."),
    ("Videos", "Files saved in /data/Videos.", "Works offline."),
    ("Jellyfin", "Your library, with TubeArchivist in it.", "Waits for the server."),
    ("Server", "A terminal on your server.", "Waits for the server."),
    ("Terminal", "A plain shell on the handheld.", "Always here if something breaks."),
    ("Settings", "Sound, brightness, Wi-Fi, battery.", ""),
]
HERE = os.path.dirname(os.path.realpath(__file__))
TESTING = " ".join(f"{k}={v}" for k, v in os.environ.items() if k.startswith(("RGDS_NOTES_", "RGDS_YOUTUBE_", "RGDS_WEB_")))
# What a tile opens: the app's name in sway, and the command. Videos runs in the terminal until it
# gets its own screens. Settings is part of Home.
OPENS = {
    "Notes": ("notes", f"env {TESTING} {HERE}/notes.py"),
    "Web": ("web", f"env {TESTING} {HERE}/web.py"),
    "YouTube": ("youtube", f"env {TESTING} {HERE}/youtube.py"),
    "Videos": ("rgds-videos", "foot -a rgds-videos -f DotGothic16:pixelsize=24 rgds-videos"),
    "Terminal": ("foot", "foot"),
}
COMPANIONS = {"rgds-videos": ("mpv",), "youtube": ("youtube-video",), "web": ("rgds.page",)}                         # come back together with it
# The Start menu: the words, the words that ask to confirm, and what it does (a message to
# rgds-padmap, which darkens the screens at once, or a command).
POWER = [
    ("Sleep", "", "sleep"),
    ("Restart", "Again to restart", "sudo -n systemctl reboot"),
    ("Power off", "Again to power off", "sudo -n systemctl poweroff"),
    ("Switch to nibOS", "Again for nibOS",
     "sudo -n /usr/local/bin/nibos-bootctl try A && sudo -n systemctl reboot"),
]
PICTURES = "theme", "sleep", "heart", "power", "nibos"            # the rows' icons
WARN = {"Switch to nibOS": "nibOS will then start every time."}  # shown up top while it asks
STEADY = 0.35                                                  # a second press sooner is a bounce
PATIENCE = 20                                                  # seconds an app gets to show up
COLUMNS = 4


def tile_at(i):
    return 49 + i % COLUMNS * 235, 103 + i // COLUMNS * 268, 217, 250


def draw_top(w, sel, now, note=""):
    clock, date, wifi, vpn, battery = now
    ground(w, wall=True)
    strip(w, "kawaii 95", (battery, vpn, wifi))
    window(w, 24, 84, 620, 285, "clock.exe", picture="clock")
    w.text(52, 118, clock, INK, 160, face="number")
    w.text(52, 303, date, INK)
    w.box(448, 168, 168, 168, SKY, LINE)
    sticker(w, 468, 213, "bunny", 128)
    name, line, state = TILES[sel]
    window(w, 24, 402, 970, 334, name.lower() + ".exe", True, name.lower())
    well(w, 59, 499, 200, 200)
    icon(w, 95, 535, name.lower(), 128)
    w.text(295, 526, name, INK, 48)
    w.text(295, 594, line, INK, 30)
    w.text(295, 644, note or state, GOLD if note else SOFT, 30)
    sticker(w, 548, 60, "cloud")
    sticker(w, 924, 352, "sakura")
    sticker(w, 902, 664, "butterfly")
    w.send()


MENU = 24, 86, 500, 582
ROWS = 1 + len(POWER)                                          # the theme, then POWER


def row_at(i):
    return 47, 166 + i * 98, 454, 88


def draw_menu(w, at, armed):
    window(w, *MENU, "start", True)
    for i, (name, confirm, _) in enumerate([("Theme: " + theme_name(), "", "")] + POWER):
        x, y, width, height = row_at(i)
        button(w, x, y, width, height, i == at)
        icon(w, x + 14, y + 12, PICTURES[i], 64)
        w.text(x + 98, y + 24, confirm if armed and i == at else name, GOLD if armed and i == at else INK)


def draw_bottom(w, sel, menu=None, armed=False):
    ground(w)
    window(w, 24, 20, 970, 632, "menu", picture="heart")
    sticker(w, 886, 0, "strawberry")
    for i, (name, *_) in enumerate(TILES):
        x, y, width, height = tile_at(i)
        button(w, x, y, width, height, i == sel)
        icon(w, x + 44, y + 28, name.lower(), 128)
        w.text(x + 108, y + 180, name, INK, 32, "middle")
    taskbar(w, "Start", (("(A)", "open"), ("(B)", "back")), menu is not None)
    if menu is not None:
        draw_menu(w, menu, armed)
    w.send()


def move(sel, way):
    """One tile over, staying inside the grid."""
    row, column = divmod(sel, COLUMNS)
    if way in ("left", "right"):
        column = min(COLUMNS - 1, max(0, column + (1 if way == "right" else -1)))
    else:
        row = min(len(TILES) // COLUMNS - 1, max(0, row + (1 if way == "down" else -1)))
    return row * COLUMNS + column


def do(action):
    """Do what a Start menu row says. Returns what to tell the user."""
    if os.environ.get("RGDS_HOME_TEST"):
        print("would do:", action, flush=True)
        return "" if action == "sleep" else "Test: " + action.split()[-1]
    try:
        if action == "sleep":
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.sendto(b"sleep", "/run/rgds-padmap.sock")
            return ""
        done = subprocess.run(["sh", "-c", action], stdin=subprocess.DEVNULL, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired) as err:
        print("start menu:", err, flush=True)
        done = False
    return "One moment..." if done else "That didn't work."


def listen():
    """Have the corner follow Wi-Fi and Tailscale at once: the kernel tells of every change."""
    known = status()[2:4]
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE) as s:
        s.bind((0, 0x101))                                      # links, and IPv6 addresses
        while True:
            try:
                s.recv(65536)
            except OSError:                                     # too many at once: look anyway
                pass
            if status()[2:4] != known:
                known = status()[2:4]
                sdl.wake()


def main():
    sdl.start("rgds-home")
    (tx, ty), (bx, by) = sorted(sdl.screens(), key=lambda at: at[1])[:2]
    top, bottom = sdl.Window("Home, top", tx, ty), sdl.Window("Home, menu", bx, by)
    sdl.S.SDL_RaiseWindow(bottom.win)
    sel, now, note = 0, status(), ""
    waiting, until = None, 0                                    # the app being opened, and its deadline
    menu, armed = None, 0                                       # the Start menu's row, and since when
    apps = set()                                                # the apps now open

    settings = Settings(bottom, sdl.wake, POWER, do)

    def draw():
        if settings.open:
            settings.draw(top, bottom, now)
            return
        draw_bottom(bottom, sel, menu, armed)
        draw_top(top, sel, now, words())

    def words():
        if menu and armed and POWER[menu - 1][0] in WARN:
            return WARN[POWER[menu - 1][0]]
        app = OPENS.get(TILES[sel][0], (None,))[0]
        return note or ("Open now. Press A to go back to it." if app in apps else "")

    def launch():
        """Open the picked tile's app, or bring it to the front."""
        nonlocal waiting, until, note
        name = TILES[sel][0]
        if name == "Settings":
            note = ""
            settings.enter()
        elif name not in OPENS:
            note = "Not yet: the server comes first."
        elif not waiting:
            app, command = OPENS[name]
            if not sway.show(app, *(COMPANIONS.get(app, ()) if app in apps else ())):
                waiting, until, note = app, time.monotonic() + PATIENCE, f"Opening {name}..."
                sway.open(command)

    draw()
    print(f"ready in {time.monotonic() - BORN:.2f} s, {top.w}x{top.h} and {bottom.w}x{bottom.h}", flush=True)
    sway = Sway(sdl.wake)
    dress.put_on(sway)
    threading.Thread(target=listen, daemon=True).start()
    apps = sway.settle(quietly=True)
    draw()
    while True:
        rest = 10 - time.time() % 10                            # wakes every 10 s for the status
        rest = min(rest, max(0, until - time.monotonic())) if waiting else rest
        if settings.keys and settings.keys.next:                # Delete is held
            rest = min(rest, max(0, settings.keys.next - time.monotonic()))
        got = sdl.event(1000 * rest)
        themed()
        if settings.keys and settings.keys.tick():
            draw()
        if waiting and time.monotonic() >= until:
            waiting, note = None, "It didn't open. Press A to try again."
            draw()
        if got is None:
            if status() != now:
                now = status()
                draw()
            continue
        if got[0] == "quit":
            return
        if got[0] == "woken":                                   # a window opened, closed or moved,
            apps = sway.settle()                                # or Start or Home was pressed, or
            now = status()                                      # Wi-Fi or Tailscale changed
            if waiting in apps:
                waiting, note = None, ""
            while sway.pressed:
                button = sway.pressed.popleft()
                if button == "home" or button.startswith("open "):
                    menu, armed = None, 0
                    settings.leave()
                    wish = button.removeprefix("open ")         # from the Y menu
                    sway.home()                                 # apps start from here, not in an app
                    if wish == "Wi-Fi":
                        settings.enter(1)
                        settings.choose()
                    elif wish in [name for name, *_ in TILES]:
                        sel = [name for name, *_ in TILES].index(wish)
                        launch()
                elif sway.focused():
                    settings.leave()
                    menu, armed = (0 if menu is None else None), 0
                else:
                    sway.fullscreen()
            draw()
            continue
        if settings.open:
            if got[0] in ("key", "tap", "drag", "lift") or got[0] == "window" and got[2] in (3, 5, 6, 14):
                if got[0] != "window" or got[2] == 14:          # 14: asked to close
                    note = settings.handle(got, bottom) or ""
                if not settings.keys or got[0] not in ("drag", "lift"):
                    draw()
            continue
        if got[0] == "tap" and got[1] == bottom.id and inside(got, *START):
            menu, armed = (0 if menu is None else None), 0
            draw()
            continue
        if menu is not None and got[0] in ("key", "tap"):
            go = got[0] == "key" and got[1] == "a" and not got[2]
            if got[0] == "tap":
                hit = [i for i in range(ROWS) if got[1] == bottom.id and inside(got, *row_at(i))]
                if hit:
                    go, armed, menu = True, armed if hit[0] == menu else 0, hit[0]
                elif not inside(got, *MENU):
                    menu, armed = None, 0
            elif got[1] in ("up", "down"):
                menu, armed = min(ROWS - 1, max(0, menu + (1 if got[1] == "down" else -1))), 0
            elif got[1] == "b":
                menu, armed = None, 0
            if go and menu == 0:                                # the menu stays, to go on to the next
                note = next_theme()
                dress.put_on(sway)
            elif go:
                _, confirm, action = POWER[menu - 1]
                if confirm and not armed:
                    armed = time.monotonic()
                elif not confirm or time.monotonic() - armed > STEADY:
                    menu, armed = None, 0
                    draw()
                    note = do(action)
            draw()
            continue
        pick, go = sel, False
        if got[0] == "key" and got[1] in ("up", "down", "left", "right"):
            pick = move(sel, got[1])
        elif got[0] == "key" and got[1] == "a" and not got[2]:
            go = True
        elif got[0] == "tap" and got[1] == bottom.id:
            for i in range(len(TILES)):
                if inside(got, *tile_at(i)):
                    pick, go = i, i == sel
        elif got[0] == "window" and got[2] in (3, 5, 6):         # shown again, or resized
            draw()
        if pick != sel:
            sel = pick
            if not waiting:
                note = ""
            draw()
        if go and not waiting:
            launch()
            draw()


main()
