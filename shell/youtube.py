#!/usr/bin/python3 -I
"""YouTube: search and results on the bottom screen, the video on the top one, up to 720p.

yt-dlp runs in a process of its own (helper()), as loading it takes a while, and looks a video up
while it's only picked, so that A finds it ready. mpv is kept waiting between videos, and is told
what to do over its socket; the buttons stay with this program. Searches aren't saved anywhere.
RGDS_YOUTUBE_MPV: more options for mpv, for testing.
"""
import collections, concurrent.futures, json, os, re, select, socket, subprocess, sys, threading, time, unicodedata
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

COUNT, ROWS = 20, 4                                            # results asked for, and shown at once
REST = 0.6                                                     # seconds on a video before it's looked up
FRESH = 3 * 3600                                               # YouTube's links work for 6 hours
SKIP, SHOWN = 10, 3.5                                          # seconds: L and R; the bar stays up
SOCKET = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "rgds-youtube.sock")
FIELD, FIND = (49, 101, 736, 72), (799, 101, 170, 72)
PAUSE = 180, 695, 160, 60


def clean(text):
    """Without line breaks, and without emoji, which the font doesn't have."""
    kept = (c if c.isprintable() else " " for c in str(text or "")
            if unicodedata.category(c) not in ("So", "Sk", "Mn", "Cf") or c in "°©®")
    return " ".join("".join(kept).split())


def length(seconds):
    m, s = divmod(int(seconds or 0), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def views(n):
    for size, unit in ((10**9, "B"), (10**6, "M"), (10**3, "K")):
        if (n or 0) >= size:
            return f"{n / size:.1f}".removesuffix(".0") + f"{unit} views"
    return "" if n is None else f"{n} views"


# --- yt-dlp, in its own process --------------------------------------------------------------

def helper():
    """Reads lines of JSON, [number, "search" or "open", words or a video's id], and answers each
    with [number, answer], in whatever order they're done."""
    answers = os.fdopen(os.dup(1), "w")
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)               # nothing else may print there
    import yt_dlp

    class Quiet:
        debug = info = warning = error = lambda self, *a, **k: None

    options = {"quiet": True, "no_warnings": True, "logger": Quiet(), "noplaylist": True}
    try:
        with open("/etc/mpv/mpv.conf") as f:
            options["format"] = next(l.split("=", 1)[1].strip() for l in f if l.startswith("ytdl-format="))
    except (OSError, StopIteration):
        pass
    mine, writing = threading.local(), threading.Lock()

    def answer(number, kind, what):
        try:
            if kind == "search":
                with yt_dlp.YoutubeDL({**options, "extract_flat": "in_playlist"}) as y:
                    got = y.extract_info(f"ytsearch{COUNT}:{what}", download=False)
                keep = ("ie_key", "id", "title", "channel", "duration", "view_count", "live_status")
                found = {"entries": [{k: x.get(k) for k in keep} for x in got.get("entries") or [] if x]}
            else:
                if not hasattr(mine, "opener"):
                    mine.opener = yt_dlp.YoutubeDL(options)
                got = mine.opener.extract_info("https://www.youtube.com/watch?v=" + what, download=False)
                parts = got.get("requested_formats") or [got]
                found = {"urls": [p["url"] for p in parts], "height": parts[0].get("height"),
                         "agent": (parts[0].get("http_headers") or {}).get("User-Agent", "")}
        except Exception as err:
            found = {"error": re.sub(r"^ERROR: (\[[^]]*\] )?([\w-]{11}: )?", "", clean(err)).split("; please report")[0]}
        with writing:
            answers.write(json.dumps([number, found]) + "\n")
            answers.flush()

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        for line in sys.stdin:
            pool.submit(answer, *json.loads(line))


if sys.argv[1:] == ["--helper"]:
    helper()
    sys.exit()

import ctypes
import sdl
from keyboard import Keyboard, field
from look import *

LIBC = ctypes.CDLL(None)


class Finder:
    """The helper, seen from here."""
    def __init__(self):
        self.count, self.then, self.done, self.p = 0, {}, collections.deque(), None

    def start(self):
        if not self.p or self.p.poll() is not None:
            self.p = subprocess.Popen([sys.executable, "-I", os.path.realpath(__file__), "--helper"],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            threading.Thread(target=self.listen, args=(self.p,), daemon=True).start()

    def ask(self, kind, what, then):
        """then(answer), from the main loop."""
        self.start()
        self.count += 1
        self.then[self.count] = then
        try:
            self.p.stdin.write(json.dumps([self.count, kind, what]) + "\n")
            self.p.stdin.flush()
        except OSError:                                        # it's ending; listen() tells
            pass

    def listen(self, p):
        for line in p.stdout:
            self.done.append(json.loads(line))
            sdl.wake()
        self.done.append((None, {"error": "yt-dlp stopped."}))
        sdl.wake()

    def answers(self):
        while self.done:
            number, found = self.done.popleft()
            for n in [number] if number else list(self.then):
                then = self.then.pop(n, None)
                if then:
                    then(found)

    def stop(self):
        if self.p:
            self.p.kill()


class Player:
    """mpv, waiting without a window until there's something to play."""
    def __init__(self):
        self.p = self.s = None
        self.playing = self.paused = self.ended = self.short = False
        self.slow = {}                                         # why it waits: {mpv's word: since when}
        self.at, self.total, self.trouble = 0, 0, ""

    def start(self):
        if self.p and self.p.poll() is None:
            return
        try:
            os.unlink(SOCKET)
        except FileNotFoundError:
            pass
        self.p = subprocess.Popen(
            ["mpv", "--idle=yes", "--input-ipc-server=" + SOCKET, "--wayland-app-id=youtube-video", "--ytdl=no",
             "--osc=no", "--osd-level=0", "--fullscreen=no", "--demuxer-max-bytes=32MiB", "--input-terminal=no", "--msg-level=all=error",
             "--title=YouTube video", *os.environ.get("RGDS_YOUTUBE_MPV", "").split()], stdin=subprocess.DEVNULL,
            preexec_fn=lambda: LIBC.prctl(1, 15))             # it ends if this program does
        self.s = None

    def connect(self):
        self.start()
        until = time.monotonic() + 5
        while not self.s:
            s = socket.socket(socket.AF_UNIX)
            try:
                s.connect(SOCKET)
                self.s = s
            except OSError:
                s.close()
                if time.monotonic() > until:
                    raise
                time.sleep(.02)
                continue
            threading.Thread(target=self.listen, args=(s,), daemon=True).start()
            for i, name in enumerate(("pause", "duration", "paused-for-cache", "seeking")):
                self.tell("observe_property", i + 1, name)

    @property
    def waiting(self):
        return any(since and time.monotonic() - since > .8 for since in self.slow.values())

    def tell(self, *command, **named):
        try:
            self.s.sendall(json.dumps({"command": named or command, "request_id": 9}).encode() + b"\n")
        except (OSError, AttributeError):                      # it was closed; listen() tells
            pass

    def listen(self, s):
        try:
            for line in s.makefile():
                news = json.loads(line)
                event, value = news.get("event"), news.get("data")
                if event == "property-change":
                    if news["name"] == "pause":
                        self.paused = bool(value)
                    elif news["name"] == "duration":
                        self.total = value or 0
                    else:                                      # skipping counts once it takes a while
                        self.slow[news["name"]] = value and (self.slow.get(news["name"]) or time.monotonic())
                elif event == "playback-restart":              # it shows now, or again after a skip
                    self.playing = True
                    self.tell("get_property", "time-pos")
                elif event == "end-file" and news.get("reason") in ("eof", "error", "quit", "stop"):
                    self.playing, self.ended = False, True
                    self.short = (news["reason"] == "eof" and self.at < self.total - 15
                                  or news["reason"] == "error" and self.at > 0)
                    if news["reason"] == "error":
                        self.trouble = clean(news.get("file_error") or "The video stopped.")
                elif not event and isinstance(value, (int, float)):
                    self.at = value
                else:
                    continue
                sdl.wake()
        except (OSError, ValueError):
            pass
        if self.s is s:                                        # held B on the video closes mpv
            self.s, self.playing, self.ended = None, False, True
            sdl.wake()

    def play(self, urls, agent, at=0):
        """The picture and the sound come apart; mpv takes them as one list (an EDL)."""
        self.connect()
        self.at, self.total = at, 0
        self.playing = self.ended = self.short = False
        self.trouble = ""
        self.tell("set_property", "user-agent", agent)
        self.tell("set_property", "pause", False)
        target = urls[0] if len(urls) == 1 else "edl://" + ";".join(
            f"!new_stream;!no_clip;!no_chapters;%{len(u.encode())}%{u}" for u in urls)
        self.tell("loadfile", target, "replace", -1, {"start": str(int(at))})

    def bar(self, title, note):
        """The title and the time over the video. title None: take it away."""
        if title is None:
            self.tell(name="osd-overlay", id=1, format="none", data="")
            return
        color = lambda c: (lambda c: f"&H{c[5:7]}{c[3:5]}{c[1:3]}&")(sdl.COLORS[c])
        box = lambda x, y, w, h, c: (f"{{\\an7\\pos({x},{y})\\bord0\\shad0\\1c{color(c)}\\p1}}"
                                     f"m 0 0 l {w} 0 {w} {h} 0 {h}")
        words = lambda x, y, text, c, an: (f"{{\\an{an}\\pos({x},{y})\\bord0\\shad0\\fnDotGothic16\\fs46.3\\q2"
                                           f"\\1c{color(c)}}}" + re.sub(r"[{}\\]", " ", text))
        part = min(1, self.at / self.total) if self.total else 0
        self.tell(name="osd-overlay", id=1, format="ass-events", res_x=1024, res_y=768, data="\n".join((
            box(24, 588, 970, 150, LINE), box(27, 591, 964, 144, PAPER),
            words(52, 608, title, INK, 7), words(966, 608, note, GOLD, 9),
            words(52, 672, length(self.at), INK, 7), words(966, 672, length(self.total) if self.total else "live", INK, 9),
            box(200, 676, 620, 32, LINE), box(203, 679, 614, 26, WELL),
            box(207, 683, max(1, round(606 * part)), 18, FILL))))

    def stop(self):
        if self.p:
            self.p.terminate()


class YouTube:
    def __init__(self, top, bottom):
        self.top, self.bottom, self.now, self.over = top, bottom, status(), False
        self.finder, self.player = Finder(), Player()
        self.query, self.found, self.at, self.first, self.touch = "", [], 0, 0, None
        self.known, self.looking, self.since = {}, None, 0     # videos looked up: {id: (when, answer)}
        self.wanted = self.on = None                           # the video to open, and the one that's on
        self.note, self.wrong = "", False
        self.bar_until, self.next, self.again = 0, 0, 0        # again: times it was opened again
        self.finder.start()                                    # it loads while the name is typed
        self.type()

    def type(self):
        self.screen = "type"
        self.keys = Keyboard(self.bottom, self.query, "search", most=200)
        self.grab()

    def grab(self):
        for w in (self.top, self.bottom):                      # L2 and R2 would move a window
            sdl.grab(w, True)

    def say(self, note="", wrong=False):
        self.note, self.wrong = note, wrong

    # --- searching ---------------------------------------------------------------------------

    def search(self, query):
        self.query, self.screen, self.found = query, "list", []
        self.keys.close()
        self.keys = None
        self.grab()
        self.say("Searching...")

        def then(got):
            if self.query != query or self.screen != "list":
                return
            if got.get("error"):
                self.say(got["error"], True)
                return
            for x in got["entries"]:                           # not the channels and playlists
                if x.get("ie_key") == "Youtube" and x.get("id"):
                    live = x.get("live_status") == "is_live"
                    self.found.append((x["id"], clean(x.get("title")), clean(x.get("channel")),
                                       "live" if live else length(x.get("duration")), views(x.get("view_count"))))
            self.say("" if self.found else "Nothing found.")
            self.player.start()
            self.pick(0)
        self.finder.ask("search", query, then)

    def pick(self, at):
        self.at = max(-1, min(len(self.found) - 1, at))        # -1: the search field
        self.since = time.monotonic()
        if self.at >= 0:
            self.first = max(self.at - ROWS + 1, min(self.at, self.first))
        if self.found and not self.wanted:                      # keeps "Searching..." and "Nothing found."
            self.say()

    def ready(self, video):
        when, got = self.known.get(video, (0, None))
        return got if got and time.monotonic() - when < FRESH else None

    def look_up(self, video):
        """Have YouTube's links for it found, one video at a time."""
        self.looking = video

        def then(got):
            self.looking = None
            if not got.get("error"):
                self.known[video] = time.monotonic(), got
            if self.wanted == video:
                if got.get("error"):
                    self.wanted = None
                    self.say(got["error"], True)
                else:
                    self.start(video)
            elif self.wanted:
                self.look_up(self.wanted)
        self.finder.ask("open", video, then)

    # --- playing -----------------------------------------------------------------------------

    def open(self, at):
        self.pick(at)
        video = self.found[self.at][0]
        if video == self.on and self.player.playing:
            self.pause()
            return
        self.wanted, self.again = video, 0
        self.say("Opening...")
        if self.ready(video):
            self.start(video)
        elif not self.looking:
            self.look_up(video)

    def start(self, video, at=0):
        self.on, got = video, self.ready(video)
        self.name = next((f[1] for f in self.found if f[0] == video), "")
        self.height = got.get("height")
        try:
            self.player.play(got["urls"], got["agent"], at)
        except OSError as err:
            self.wanted = self.on = None
            self.say(f"The player didn't start: {err}", True)

    def pause(self):
        self.player.tell("cycle", "pause")
        self.show_bar()

    def skip(self, seconds):
        self.player.tell("seek", seconds, "relative")
        self.show_bar()

    def stop(self):
        self.wanted = self.on = None
        self.say()
        self.player.tell("stop")

    def show_bar(self):
        self.bar_until = time.monotonic() + SHOWN
        self.player.tell("get_property", "time-pos")

    def heard(self):
        """What mpv said since."""
        p = self.player
        if p.ended:
            p.ended = False
            if p.short and self.on and not self.wanted and self.again < 3 and self.ready(self.on):
                self.again += 1                                # the connection was lost, not the end
                self.wanted = self.on
                self.say("The connection dropped. Opening it again...")
                self.start(self.on, p.at)
            elif not self.wanted or p.trouble:
                if p.trouble and self.on:
                    self.known.pop(self.on, None)              # a link may have gone stale
                    self.say(p.trouble, True)
                self.on = self.wanted = None
        if p.playing and self.wanted == self.on:
            self.wanted = None
            self.say()
            self.show_bar()

    def draw_bar(self):
        p = self.player
        if not p.playing:
            self.bar_up = False
        elif p.paused or p.waiting or time.monotonic() < self.bar_until:
            note = "loading" if p.waiting else "paused" if p.paused else f"{self.height}p" if self.height else ""
            name = self.name if len(self.name) < 40 else self.name[:39] + "…"
            p.bar(name, note)
            self.bar_up = True
        elif getattr(self, "bar_up", False):
            p.bar(None, "")
            self.bar_up = False

    # --- buttons and touch -------------------------------------------------------------------

    def rest(self):
        now = time.monotonic()
        times = [10 - time.time() % 10]
        if self.keys and self.keys.next:
            times.append(self.keys.next - now)
        if self.player.playing and not self.player.paused:
            times.append(1)
        if self.may_look():
            times.append(self.since + REST - now)
        return max(0.01, min(times))

    def may_look(self):
        return (self.screen == "list" and self.at >= 0 and self.found and not self.looking and not self.wanted
                and self.found[self.at][0] not in self.known)

    def tick(self):
        new = bool(self.keys and self.keys.tick())
        if self.may_look() and time.monotonic() >= self.since + REST:
            self.known[self.found[self.at][0]] = 0, None       # ahead of time only once
            self.look_up(self.found[self.at][0])
        if self.player.playing and time.monotonic() >= self.next:
            self.next = time.monotonic() + .9
            self.player.tell("get_property", "time-pos")
        if status() != self.now:
            self.now, new = status(), True
        return new

    def handle(self, got):
        """True if there's something new to draw."""
        kind = got[0]
        if kind == "woken":
            before = self.look()
            self.finder.answers()
            self.heard()
            return self.look() != before
        if self.keys:
            said = self.keys.handle(got)
            if said == "enter" and self.keys.text.strip():
                self.search(self.keys.text.strip())
            elif said == "back":
                if self.found:
                    self.keys.close()
                    self.keys, self.screen = None, "list"
                    self.grab()
                else:
                    self.over = True
        elif kind == "window" and got[2] == 14:
            self.back()
        elif kind == "key":
            self.key(got[1], got[2])
        elif kind in ("tap", "drag", "lift") and got[1] == self.bottom.id:
            self.finger(got)
        return kind not in ("drag", "lift") or not self.keys

    def look(self):
        """What the screens depend on, apart from the buttons."""
        p = self.player
        return self.screen, len(self.found), self.note, self.on, p.playing, p.paused

    def back(self):
        if self.on or self.wanted:
            self.stop()
        else:
            self.over = True

    def key(self, key, held):
        if key in ("up", "down"):
            self.pick(self.at + (1 if key == "down" else -1))
        elif key in ("tab", "backtab") and self.player.playing:
            self.skip(SKIP if key == "tab" else -SKIP)
        elif held:
            return
        elif key == "b":
            self.back()
        elif key == "x" and self.player.playing:
            self.pause()
        elif key == "a":
            if self.at < 0 or not self.found:
                self.type()
            else:
                self.open(self.at)

    def finger(self, got):
        kind = got[0]
        if kind == "tap":
            self.touch = got[3], self.first, False
            if inside(got, *START):
                self.back()
            elif self.player.playing and inside(got, *PAUSE):
                self.pause()
            elif inside(got, *FIELD) or inside(got, *FIND):
                self.type()
            else:
                return
            self.touch = None
        elif kind == "drag" and self.touch:                    # drag the list to see more of it
            from_y, first, moved = self.touch
            by = round((from_y - got[3]) / 112)
            self.touch = from_y, first, moved or bool(by)
            self.first = max(0, min(len(self.found) - ROWS, first + by))
        elif kind == "lift" and self.touch:
            (from_y, _, moved), self.touch = self.touch, None
            i = self.first + (from_y - 187) // 112
            if not moved and 187 <= from_y < 187 + ROWS * 112 and i < len(self.found):
                self.open(i)

    # --- drawing -----------------------------------------------------------------------------

    def draw(self):
        clock, _, wifi, vpn, battery = self.now
        w = self.top
        ground(w, wall=True)
        strip(w, "youtube", (clock, battery, vpn, wifi))
        window(w, 24, 84, 970, 652, "youtube.exe", picture="youtube")
        if self.keys:
            w.text(64, 180, "Search YouTube", INK, 48)
            w.text(64, 262, "What are you looking for?", SOFT, 30)
            field(w, 64, 312, 890, 200, self.keys.text, self.keys.at)
            hint(w, 64, 540, "(L) (R) move the cursor", SOFT)
        else:
            y = 180
            if self.found and self.at >= 0:
                _, title, channel, long, seen = self.found[self.at]
                for line in w.lines(title, 44, 890, 4):
                    w.text(64, y, line, INK, 44)
                    y += 58
                w.text(64, y + 14, w.fit(channel, 32, 890), INK, 32)
                w.text(64, y + 64, "   ".join(x for x in (long, seen) if x), SOFT, 32)
                y += 140
            for line in w.lines(self.note, 32, 890, 3):
                w.text(64, y, line, GOLD if self.wrong else RING, 32)
                y += 44
        w.send()
        if self.keys:
            self.keys.draw()
        else:
            self.draw_list(self.bottom)

    def draw_list(self, w):
        ground(w)
        window(w, 24, 20, 970, 632, "results", picture="list")
        sticker(w, 886, 0, "fish")
        count, on = len(self.found), self.at < 0
        if count > ROWS:
            w.text(872, 34, f"{self.first + 1}-{min(count, self.first + ROWS)} of {count}", TITLEINK, 28, "right")
        well(w, *FIELD, on)
        w.text(71, 118, w.fit(self.query, 32, 690), INK, 32)
        button(w, *FIND)
        w.text(884, 118, "Search", INK, 32, "middle")
        if not count:
            w.text(71, 220, w.fit(self.note, 30, 870), GOLD if self.wrong else SOFT, 30)
        for i, (video, title, _, long, _) in enumerate(self.found[self.first:self.first + ROWS]):
            on, y = self.first + i == self.at, 187 + i * 112
            button(w, 49, y, 920, 98, on)
            well(w, 61, y + 14, 124, 70)
            word = ("wait" if video == self.wanted else "" if video != self.on else
                    "paused" if self.player.paused else "on")
            if word:
                w.text(123, y + 34, word, RING, 24, "middle")
            else:
                w.picture(91, y + 17, "youtube", 64)
            wide = w.text(949, y + 30, long, INK, 32, "right")
            w.text(205, y + 30, w.fit(title, 32, 724 - wide), INK, 32)
        busy = self.on or self.wanted
        if self.player.playing:
            taskbar(w, "Stop", (("(X)", "pause"), ("(L) (R)", "10 seconds"), ("(B)", "stop")))
            button(w, *PAUSE)
            w.text(260, 706, "Play" if self.player.paused else "Pause", INK, 32, "middle")
        else:
            taskbar(w, "Stop" if busy else "Home", (("(A)", "play"), ("(B)", "stop" if busy else "back")))
        w.send()


def main():
    sdl.start("youtube")
    (tx, ty), (bx, by) = sorted(sdl.screens(), key=lambda at: at[1])[:2]
    top, bottom = sdl.Window("YouTube, top", tx, ty), sdl.Window("YouTube, list", bx, by)
    sdl.S.SDL_RaiseWindow(bottom.win)
    app = YouTube(top, bottom)
    app.draw()
    try:
        while not app.over:
            got = sdl.event(1000 * app.rest())
            if got and got[0] == "quit":
                break
            new = app.tick()
            new = themed() or new
            if got and got[0] != "other":
                new = app.handle(got) or new
            app.draw_bar()
            if new and not app.over:
                app.draw()
    finally:
        app.finder.stop()
        app.player.stop()


main()
