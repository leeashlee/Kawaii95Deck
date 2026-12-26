"""The theme for what isn't drawn by the shell: the terminal, the Y menu, the volume bar, the
on-screen keyboard, and sway's line and background.

Home calls put_on() at its start and after a theme switch. The programs' own settings stay in /etc;
the colours go into small files in ~/.config on top of those, written only when they change. A
file there without our first line is the user's own, and is left alone. What's running changes at
once: a terminal hears of its new colours as a program in it would tell them, and rgds-wob and
rgds-osk start the volume bar and the keyboard again when they are told to stop.
"""
import os, signal, threading
import look, sdl

CONFIG = os.path.dirname(os.path.dirname(look.CHOICE))
MARK = "# Written by Home at each theme switch (dress.py). Without this line, Home leaves it alone.\n"
# The terminal's red, green, yellow, blue, magenta and cyan. The rest are the theme's own. On each
# background they have a contrast of 5 or more, which the usual Rosé Pine Dawn doesn't.
HUES = {"dawn": "a8324f 286983 8a5a0c 3d717a 76598f a04a62",
        "girly": "b3245f 2a7355 8a5a0c 34659c 7a4bb8 b83a76",
        "moon": "eb6f92 5aa9cc f6c177 9ccfd8 c4a7e7 ea9a97"}
one = threading.Lock()


def put_on(sway):
    """Take up the theme of the moment, in the background."""
    threading.Thread(target=dress, args=(sway,), daemon=True).start()


def dress(sway):
    with one:                                                  # after quick switches, the last one wins
        try:
            put_all(sway)
        except OSError as err:                                 # colours must not stop Home
            print("dress:", err, flush=True)


def put_all(sway):
    c = {name: sdl.COLORS[name][1:] for name in look.NAMES}
    hues = HUES[look.theme].split()
    c["MILD"] = c["WELL"] if c["WELL"] != c["GROUND"] else c["SEL"]        # has to show on the background
    # 8: soft text. 16: behind the picked row, in rgds-videos.
    palette = dict(enumerate([c["MILD"], *hues, c["INK"], c["SOFT"], *hues, c["INK"], c["SEL"]]))
    names = [f"regular{i}" for i in range(8)] + [f"bright{i}" for i in range(8)] + ["16"]
    lines = [f"{name}={palette[i]}" for i, name in enumerate(names)]
    keep("foot/foot.ini", "\n".join([
        "include=/etc/xdg/foot/foot.ini", "[colors-dark]", f"background={c['GROUND']}", f"foreground={c['INK']}",
        f"selection-background={c['SEL']}", f"selection-foreground={c['INK']}", f"cursor={c['GROUND']} {c['RING']}",
        "dim-blend-towards=" + ("black" if look.theme == "moon" else "white"), *lines]))
    keep("fuzzel/fuzzel.ini", "\n".join([
        "include=/etc/xdg/fuzzel/fuzzel.ini", "[colors]"] + [f"{name}={c[of]}ff" for name, of in (
            ("background", "PAPER"), ("text", "INK"), ("prompt", "RING"), ("placeholder", "SOFT"), ("input", "INK"),
            ("match", "RING"), ("selection", "SEL"), ("selection-text", "INK"), ("selection-match", "RING"),
            ("border", "LINE"))]))
    with open("/etc/rgds/wob.ini") as f:                       # it has no include
        bar = [line for line in f.read().splitlines() if line and not line.startswith("#")]
    colors = {"border_color": c["LINE"], "background_color": c["PAPER"], "bar_color": c["FILL"]}
    start = bar.index("[style.muted]")
    bar = [f"{key}={colors[key]}ff" if key in colors and i < start else line
           for i, line in enumerate(bar) for key in [line.split("=")[0]]]
    bar[start + 1:] = [f"bar_color={c['SOFT']}ff", f"border_color={c['LINE']}ff"]
    stop = {"wob"} if keep("rgds/wob.ini", "\n".join(bar)) else set()
    if keep("rgds/osk", " ".join(f"--{name} {c[of]}" for name, of in (
            ("bg", "GROUND"), ("fg", "PAPER"), ("fg-sp", "MILD"), ("press", "MAIN"), ("press-sp", "MAIN"),
            ("swipe", "MAIN"), ("swipe-sp", "MAIN"), ("text", "INK"), ("text-sp", "SOFT")))):
        stop.add("wvkbd-mobintl")
    news = "".join(f"\x1b]{what}\x1b\\" for what in (
        *(f"4;{i};#{color}" for i, color in palette.items()), f"10;#{c['INK']}", f"11;#{c['GROUND']}",
        f"12;#{c['RING']}", f"17;#{c['SEL']}", f"19;#{c['INK']}"))
    for terminal in running(stop):
        tell(terminal, news)
    sway.run(f"output * bg #{c['GROUND']} solid_color", f"bar bar-1 colors background #{c['GROUND']}",
             f"bar bar-1 colors statusline #{c['INK']}", f"bar bar-1 colors separator #{c['SOFT']}")


def keep(name, text):
    """Write the file if it's ours and says something else. True if it did."""
    path = os.path.join(CONFIG, name)
    try:
        with open(path) as f:
            now = f.read()
    except FileNotFoundError:
        now = None
    new = MARK + text + "\n"
    if now == new or now is not None and not now.startswith(MARK):
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w") as f:
        f.write(new)
    os.replace(path + ".new", path)
    return True


def running(stop):
    """Tell these programs to stop, and find the screens of the open terminals."""
    parents, feet = [], set()
    for pid in filter(str.isdigit, os.listdir("/proc")):
        stat = look.read(f"/proc/{pid}/stat")
        name, rest = stat[stat.find("(") + 1:stat.rfind(")")], stat[stat.rfind(")") + 2:].split()
        if not rest:                                           # it just ended
            continue
        if name == "foot":
            feet.add(pid)
        if name in stop:
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:                                    # it just ended, or isn't ours
                pass
        parents.append((rest[1], int(rest[4])))
    return {(tty & 0xff) | (tty >> 12 & 0xfff00) for parent, tty in parents if parent in feet and tty >> 8 & 0xfff == 136}


def tell(terminal, words):
    try:
        fd = os.open(f"/dev/pts/{terminal}", os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
        os.write(fd, words.encode())
        os.close(fd)
    except OSError:                                            # closed meanwhile, or busy
        pass
