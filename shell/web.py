#!/usr/bin/python3 -I
"""The web: the page on the top screen (page.py), and on the bottom one the links that are in view,
big enough to tap, with the address above them.

The D-pad goes from link to link and moves the page along, L and R go a screen up and down, A opens,
B goes back, X opens the menu and Y the address. Dragging on the bottom screen moves the page.
Pages' own scripts are off, which makes most of them light enough, but for the sites chosen in the
menu. Favourites and those sites are in ~/.config/rgds/web.json; what was visited isn't kept.
RGDS_WEB_CHOICES: another file for them, for testing.
"""
import collections, json, os, re, subprocess, sys, threading, time, unicodedata, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import sdl
from keyboard import Keyboard, field
from look import *

ROWS, TALL, FIRST = 4, 112, 187
BAR, ARROW = (909, FIRST, 60, ROWS * TALL - 14), 64           # the scrollbar, and the arrows at its ends
FIELD, MENU = (49, 101, 736, 72), (799, 101, 170, 72)
CHOICES = os.environ.get("RGDS_WEB_CHOICES") or os.path.join(os.path.dirname(CHOICE), "web.json")
SEARCH = "https://html.duckduckgo.com/html/?q="                # works without scripts
START_WITH = {"favourites": [["ynet", "https://www.ynet.co.il/"], ["N12", "https://www.n12.co.il/"],
                             ["ויקיפדיה", "https://he.wikipedia.org/"], ["Wikipedia", "https://en.wikipedia.org/"]],
              "scripts": ["n12.co.il", "mako.co.il"], "size": 1.0}
SIZES = 1.0, 1.25, 1.5, 0.8
SCOPE = "rgds-web-page.scope"
# The page gets this much and no more: the kernel ends it, and not Home, if it's too heavy.
LIMITS = ["systemd-run", "--user", "--scope", "-q", "--collect", "--unit=" + SCOPE, "-p", "MemoryMax=580M",
          "-p", "MemorySwapMax=450M", "-p", "OOMPolicy=continue"]


def clean(text):
    """Without line breaks, and without emoji, which the font doesn't have."""
    kept = (c if c.isprintable() else " " for c in str(text or "")
            if unicodedata.category(c) not in ("So", "Sk", "Mn", "Cf") or c in "°©®")
    return " ".join("".join(kept).split())


def host(address):
    found = re.match(r"https?://(?:www\.|m\.)?([^/:?#]+)", address or "")
    return found[1].lower() if found else ""


def address_of(words):
    """What was typed, as an address, or a search for it."""
    if re.match(r"https?://", words):
        return words
    if " " not in words and re.match(r"(localhost|[\w-]+(\.[\w-]+)*\.[a-zA-Z]{2,}|\d+(\.\d+){3})(:\d+)?([/?#]|$)", words):
        return "https://" + words
    return SEARCH + urllib.parse.quote_plus(words)


class Choices:
    def __init__(self):
        self.all = json.loads(json.dumps(START_WITH))
        try:
            with open(CHOICES) as f:
                got = json.load(f)
            self.all.update({k: got[k] for k in self.all if isinstance(got.get(k), type(self.all[k]))})
        except (OSError, ValueError, AttributeError):
            pass

    def save(self):
        try:
            os.makedirs(os.path.dirname(CHOICES), exist_ok=True)
            with open(CHOICES + ".new", "w") as f:
                json.dump(self.all, f, ensure_ascii=False, indent=1)
            os.replace(CHOICES + ".new", CHOICES)              # whole, or not at all
            return ""
        except OSError as err:
            print("web:", err, flush=True)
            return "It couldn't be saved."


class Page:
    """page.py, seen from here."""
    def __init__(self):
        self.p, self.said = None, collections.deque()

    def start(self):
        if self.p and self.p.poll() is None:
            return
        self.sweep()
        self.p = subprocess.Popen([*LIMITS, sys.executable, "-I", os.path.join(os.path.dirname(os.path.realpath(__file__)), "page.py")],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self.listen, args=(self.p,), daemon=True).start()
        self.tell("look_like", {"ground": sdl.COLORS["GROUND"], "ink": sdl.COLORS["INK"], "ring": sdl.COLORS["FILL"]})

    def tell(self, *what):
        try:
            self.p.stdin.write(json.dumps(what) + "\n")
            self.p.stdin.flush()
        except (OSError, AttributeError, ValueError):          # it ended; listen() tells
            pass

    def listen(self, p):
        for line in p.stdout:
            try:
                self.said.append(json.loads(line))
            except ValueError:
                continue
            sdl.wake()
        if p is self.p:
            self.said.append({"gone": True})
            sdl.wake()

    def sweep(self):
        """End whatever is left of a page, stuck or not."""
        subprocess.run(["systemctl", "--user", "kill", "-s", "KILL", SCOPE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self):
        p, self.p = self.p, None
        if p:
            self.sweep()
            p.kill()
            p.wait()


class Web:
    def __init__(self, top, bottom):
        self.top, self.bottom, self.now, self.over = top, bottom, status(), False
        self.choices, self.page, self.keys, self.filling = Choices(), Page(), None, None
        self.at, self.first, self.touch, self.menu, self.held = 0, 0, None, None, None
        self.note, self.wrong = "", False
        self.list()
        self.grab()
        self.page.start()                                      # it takes some 5 seconds: before it's asked for

    def grab(self):
        for w in (self.top, self.bottom):                      # L2 and R2 would move a window
            sdl.grab(w, True)

    def say(self, note="", wrong=False):
        self.note, self.wrong = note, wrong

    def list(self):
        """The favourites, with no page."""
        self.address = self.title = ""
        self.links, self.on, self.part, self.busy, self.done, self.can_go_back = [], -1, 0, False, 0, False
        self.at, self.first = 0, 0

    @property
    def rows(self):
        return self.links if self.address else self.choices.all["favourites"]

    # --- pages ---------------------------------------------------------------------------------

    def open(self, address, name=""):
        self.page.start()
        self.links, self.on, self.first, self.part = [], -1, 0, 0
        self.address, self.title, self.busy, self.done = address, "", True, 0
        self.say()
        self.page.tell("size", self.choices.all["size"])
        self.page.tell("open", address, name or host(address), self.choices.all["scripts"])

    def close(self):
        self.page.tell("close")
        self.say()
        self.list()

    def heard(self):
        while self.page.said:
            got = self.page.said.popleft()
            if got.get("focus"):                               # clicked with the stick: the buttons stay here
                subprocess.Popen(["swaymsg", "-q", '[title="^Web, links$"] focus'], stderr=subprocess.DEVNULL)
            if got.get("gone"):
                if self.address:
                    self.say("The page stopped. Open it again?", True)
                    self.list()
            if not self.address:
                continue
            if "progress" in got:
                self.done = got["progress"]
            if "state" in got:
                self.busy = got["state"] != "done"
                self.can_go_back = got["back"]
                if host(got["address"]):
                    self.address = got["address"]
                if got["state"] == "start":
                    self.say()
                    self.links, self.on, self.first = [], -1, 0
            if "note" in got:
                self.say(got["note"])
            if "trouble" in got:
                self.say(got["trouble"], True)
                self.busy, self.links, self.on = False, [], -1
                self.can_go_back = got.get("back", self.can_go_back)
            if "look" in got:
                look, was = got["look"], (self.links, self.on, self.part)
                self.links = [(clean(words), typed) for words, typed in look["links"]]
                self.title, self.part, self.on = clean(look["title"]), look["part"], look["on"]
                if self.part != was[2] and self.on < 0:
                    self.first = 0                             # other links: from the first one
                elif self.on >= 0 and (self.links, self.on) != was[:2]:
                    self.first = max(self.on - ROWS + 1, min(self.on, self.first))
                self.first = max(0, min(len(self.links) - ROWS, self.first))
            if "typing" in got and not self.keys:
                self.type(got["typing"])

    def type(self, filling=None):
        """The keyboard, for the address, or for a field in the page."""
        self.filling, self.menu = filling, None
        text = filling["type"] if filling else "" if SEARCH in self.address else self.address.removeprefix("https://")
        self.keys = Keyboard(self.bottom, text, "ok" if filling else "go", most=2000)
        self.grab()
        if self.address:
            self.show_page(False)

    def typed(self, words):
        self.keys.close()
        self.keys = None
        self.grab()
        filling, self.filling = self.filling, None
        if self.address:
            self.show_page(True)
        if words is None:
            return
        if filling:
            self.page.tell("put", words)
        elif words.strip():
            self.open(address_of(words.strip()))

    def show_page(self, on):
        """The page makes room on the top screen for what's being typed."""
        self.page.tell("show", on)

    # --- the menu ------------------------------------------------------------------------------

    def favourite(self):
        return next((f for f in self.choices.all["favourites"] if f[1] == self.address), None)

    def options(self):
        """[(words, what it does)]"""
        name, scripts = host(self.address), self.choices.all["scripts"]
        on = any(name == s or name.endswith("." + s) for s in scripts)
        size = self.choices.all["size"]
        return [("Remove from favourites" if self.favourite() else "Add to favourites", self.keep),
                (f"Scripts: {'on' if on else 'off'} for {name}", self.scripts),
                (f"Text size: {round(100 * size)}%", self.size),
                ("Load it again", self.again),
                ("Open in Dillo (lighter)", self.dillo)]

    def keep(self):
        kept = self.choices.all["favourites"]
        if self.favourite():
            kept.remove(self.favourite())
            self.say(self.choices.save() or "Removed.")
        else:
            kept.append([self.title[:60] or host(self.address), self.address])
            self.say(self.choices.save() or "Added.")

    def scripts(self):
        name, chosen = host(self.address), self.choices.all["scripts"]
        on = [s for s in chosen if name == s or name.endswith("." + s)]
        for s in on:
            chosen.remove(s)
        if not on:
            chosen.append(name)
        self.say(self.choices.save())
        self.busy = True
        self.page.tell("scripts", chosen)

    def size(self):
        now = self.choices.all["size"]
        self.choices.all["size"] = SIZES[(SIZES.index(now) + 1) % len(SIZES)] if now in SIZES else SIZES[0]
        self.say(self.choices.save())
        self.page.tell("size", self.choices.all["size"])
        return True                                            # the menu stays, to press it again

    def again(self):
        self.busy = True
        self.say()
        self.page.tell("reload")

    def dillo(self):
        subprocess.Popen(["dillo", self.address], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.over = True                                       # it needs the room

    def choose(self, i):
        options = self.options()
        if 0 <= i < len(options) and not options[i][1]():
            self.menu = None

    # --- buttons and touch ---------------------------------------------------------------------

    def rest(self):
        times = [10 - time.time() % 10]
        if self.keys and self.keys.next:
            times.append(self.keys.next - time.monotonic())
        return max(0.01, min(times))

    def tick(self):
        new = bool(self.keys and self.keys.tick())
        if status() != self.now:
            self.now, new = status(), True
        return new

    def handle(self, got):
        """True if there's something new to draw."""
        kind = got[0]
        if kind == "woken":
            before = self.look()
            self.heard()
            return self.look() != before
        if self.keys:
            said = self.keys.handle(got)
            if said in ("enter", "back"):
                self.typed(self.keys.text if said == "enter" else None)
        elif kind == "window" and got[2] == 14:                # B held
            self.over = True
        elif kind == "key":
            self.key(got[1], got[2])
        elif kind in ("tap", "drag", "lift") and got[1] == self.bottom.id:
            return self.finger(got)
        return kind not in ("drag", "lift")

    def look(self):
        """What the bottom screen depends on, apart from the buttons."""
        return (self.address, self.title, self.links, self.on, self.first, self.busy, int(self.done * 20), int(self.part * 100),
                self.note, bool(self.keys), self.can_go_back)

    def back(self):
        if self.menu is not None:
            self.menu = None
        elif not self.address:
            self.over = True
        elif self.can_go_back:
            self.say()
            self.busy = True
            self.page.tell("back")
        else:
            self.close()

    def key(self, key, held):
        if self.menu is not None:
            if key in ("up", "down"):
                self.menu = max(0, min(len(self.options()) - 1, self.menu + (1 if key == "down" else -1)))
            elif key == "a" and not held:
                self.choose(self.menu)
            elif key in ("b", "x") and not held:
                self.menu = None
        elif key in ("up", "down"):
            way = 1 if key == "down" else -1
            if self.address:
                self.page.tell("step", way)
            else:
                self.at = max(-1, min(len(self.rows) - 1, self.at + way))      # -1: the address
                if self.at >= 0:
                    self.first = max(self.at - ROWS + 1, min(self.at, self.first))
        elif key in ("tab", "backtab") and self.address:
            self.page.tell("by", .7 if key == "tab" else -.7)       # the last third stays in view
        elif held:
            return
        elif key == "a":
            if self.address:
                self.page.tell("press", -1)                    # the page knows best which one is on by now
            elif self.at < 0 or not self.rows:
                self.type()
            else:
                self.open(self.rows[self.at][1], self.rows[self.at][0])
        elif key == "b":
            self.back()
        elif key == "x" and self.address:
            self.menu = 0
        elif key == "y":
            self.type()

    def thumb(self):
        """The scrollbar's handle: where it is and how tall, or None when every row is in view."""
        rows, room = len(self.rows), BAR[3] - 2 * ARROW
        if rows <= ROWS:
            return None
        tall = max(56, room * ROWS // rows)
        return BAR[1] + ARROW + (room - tall) * self.first // (rows - ROWS), tall

    def scroll_to(self, first):
        was, self.first = self.first, max(0, min(len(self.rows) - ROWS, first))
        return self.first != was

    def slide(self, y):
        """The handle follows the finger."""
        if not self.thumb():
            return False
        tall = self.thumb()[1]
        part = (y - self.held - BAR[1] - ARROW) / (BAR[3] - 2 * ARROW - tall)
        return self.scroll_to(round(part * (len(self.rows) - ROWS)))

    def finger(self, got):
        kind = got[0]
        if self.held is not None and kind != "tap":
            if kind == "drag":
                return self.slide(got[3])
            self.held = None
            return False
        if kind == "tap":
            self.touch = self.held = None
            if inside(got, *START):
                if self.menu is not None:
                    self.menu = None
                elif self.address:
                    self.close()
                else:
                    self.over = True
            elif self.menu is not None:
                if 118 <= got[3] < 118 + 5 * 104:
                    self.menu = (got[3] - 118) // 104
                    self.choose(self.menu)
            elif inside(got, *FIELD):
                self.type()
            elif self.thumb() and inside(got, *BAR):
                (at, tall), y = self.thumb(), got[3]
                if y < BAR[1] + ARROW or y >= BAR[1] + BAR[3] - ARROW:
                    return self.scroll_to(self.first + (ROWS if y > at else -ROWS))
                self.held = y - at if at <= y < at + tall else tall // 2
                return self.slide(y)
            elif inside(got, *MENU):
                if self.address:
                    self.menu = 0
                else:
                    self.type()
            else:
                self.touch = got[3], got[3], self.first, False
                return False
            return True
        if not self.touch:
            return False
        from_y, last, first, moved = self.touch
        if kind == "drag":
            if not self.address:                               # the favourites
                by = round((from_y - got[3]) / TALL)
                self.touch = from_y, last, first, moved or bool(by)
                was, self.first = self.first, max(0, min(len(self.rows) - ROWS, first + by))
                return self.first != was
            if abs(got[3] - last) >= 40:                       # the page, a bit at a time
                self.page.tell("by", (last - got[3]) / 400)
                self.touch = from_y, got[3], first, True
            return False
        self.touch = None                                      # lifted
        i = self.first + (from_y - FIRST) // TALL
        if moved or not FIRST <= from_y < FIRST + ROWS * TALL or i >= len(self.rows):
            return False
        if self.address:
            self.on = i
            self.page.tell("press", i)
        else:
            self.at = i
            self.open(self.rows[i][1], self.rows[i][0])
        return True

    # --- drawing -------------------------------------------------------------------------------

    def words(self, w, x, y, width, text, most=2, color=INK):
        """Up to two lines, from the right if they're Hebrew."""
        lines = w.lines(text, 32, width, most)
        y += (most - len(lines)) * 19
        for i, line in enumerate(lines):
            if sdl.right_to_left(text):
                w.text(x + width, y + i * 38, line, color, 32, "right")
            else:
                w.text(x, y + i * 38, line, color, 32)

    def draw(self):
        clock, _, wifi, vpn, battery = self.now
        w = self.top
        if self.keys or not self.address:                      # the page covers it otherwise
            ground(w, wall=True)
            strip(w, "web", (clock, battery, vpn, wifi))
            window(w, 24, 84, 970, 652, "web.exe", picture="web")
            if self.keys:
                f = self.filling
                w.text(64, 180, "In the page" if f else "Where to?", INK, 48)
                w.text(64, 262, w.fit(clean(f["what"]) or "What should it say?", 32, 890) if f else "An address, or words to search for.", SOFT, 30)
                text = "*" * len(self.keys.text) if f and f["secret"] else self.keys.text
                field(w, 64, 312, 890, 200, text, self.keys.at)
                hint(w, 64, 540, "(L) (R) move the cursor", SOFT)
            else:
                here = self.rows[self.at] if 0 <= self.at < len(self.rows) else None
                w.text(64, 180, w.fit(here[0], 48, 890) if here else "Go somewhere", INK, 48)
                w.text(64, 262, w.fit(re.sub(r"^https?://(www\.)?|/$", "", here[1]), 32, 890) if here else "An address, or a search.", SOFT, 32)
                for i, line in enumerate(w.lines(self.note or "What you visit isn't kept.", 32, 890, 3)):
                    w.text(64, 560 + 44 * i, line, GOLD if self.wrong else SOFT, 32)
            w.send()
        if self.keys:
            self.keys.draw()
        elif self.menu is not None:
            self.draw_menu(self.bottom)
        else:
            self.draw_links(self.bottom)

    def draw_menu(self, w):
        ground(w)
        window(w, 24, 20, 970, 632, "this page", True, "web")
        for i, (words, _) in enumerate(self.options()):
            y = 118 + i * 104
            button(w, 49, y, 920, 88, i == self.menu)
            w.text(79, y + 26, w.fit(words, 32, 860), INK, 32)
        taskbar(w, "Back", (("(A)", "choose"), ("(B)", "back")))
        w.send()

    def draw_links(self, w):
        ground(w)
        window(w, 24, 20, 970, 632, "links" if self.address else "favourites", picture="web" if self.address else "heart")
        right = (f"Loading {round(100 * self.done)}%" if self.busy else f"{round(100 * self.part)}% down") if self.address else ""
        w.text(966, 34, right, TITLEINK, 28, "right")
        well(w, *FIELD, not self.address and self.at < 0)
        where = "" if SEARCH in self.address else re.sub(r"^https?://(www\.)?|/$", "", self.address)
        if self.address:
            self.words(w, 71, 118, 692, w.fit(self.title or where or "Search", 32, 680), 1)
        else:
            w.text(71, 118, "Address or search", SOFT, 32)
        button(w, *MENU)
        w.text(884, 118, "Menu" if self.address else "Type", INK, 32, "middle")
        rows = self.rows[self.first:self.first + ROWS]
        if self.address and (self.note or not rows):
            note = self.note or ("Opening..." if self.busy else "No links in view.")
        else:
            note = ""
        if not rows:
            for i, line in enumerate(w.lines(note or "No favourites yet.", 32, 870, 3)):
                w.text(71, 220 + 44 * i, line, GOLD if self.wrong else SOFT, 32)
        wide = 848 if self.thumb() else 920
        for i, row in enumerate(rows):
            y, at = FIRST + i * TALL, self.first + i
            on = at == (self.on if self.address else self.at)
            button(w, 49, y, wide, 98, on, WELL if self.address and row[1] else PAPER)
            self.words(w, 73, y + 13, wide - 48, row[0])
        if self.thumb():
            x, top, across, high = BAR
            at, tall = self.thumb()
            well(w, x, top, across, high)
            button(w, x, at, across, tall)
            for y, way, more in (top, 1, self.first), (top + high - ARROW, -1, self.first < len(self.rows) - ROWS):
                button(w, x, y, across, ARROW)
                for i in range(4):                             # an arrow, in big pixels
                    w.fill(x + across // 2 - 4 * (i + 1), y + ARROW // 2 + way * (4 * i - 6) - 2, 8 * (i + 1), 4, INK if more else SOFT)
        if self.address:
            hints = ("(A)", "open"), ("(X)", "menu"), ("(L) (R)", "scroll"), ("(B)", "back")
        else:
            hints = ("(A)", "open"), ("(Y)", "type"), ("(B)", "back")
        if note and rows:                                      # over the hints, for the moment
            taskbar(w, "Close", ())
            w.text(190, 706, w.fit(note, 32, 800), GOLD if self.wrong else INK, 32)
        else:
            taskbar(w, "Close" if self.address else "Home", hints)
        w.send()


def main():
    sdl.start("web")
    (tx, ty), (bx, by) = sorted(sdl.screens(), key=lambda at: at[1])[:2]
    top, bottom = sdl.Window("Web, top", tx, ty), sdl.Window("Web, links", bx, by)
    sdl.S.SDL_RaiseWindow(bottom.win)
    app = Web(top, bottom)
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
            if new and not app.over:
                app.draw()
    finally:
        app.page.stop()


main()
