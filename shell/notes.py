#!/usr/bin/python3 -I
"""Notes: the text on the top screen, the keyboard below. vault.py keeps them encrypted.

Locked, it takes the gamepad from rgds-padmap, so every button can be part of the combo. Locking
(SIGUSR1, which rgds-lock-notes.service sends just before sleep, or the Lock button) hides the note
at once, saves it, and forgets both it and the key; the combo brings it back where it was.
A note saves itself while you type. RGDS_NOTES_PAD is for testing, as are vault.py's.
"""
import collections, functools, os, re, select, signal, sys, threading, time, types
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import evdev
from evdev import ecodes as e
import sdl, sway, vault
from keyboard import Keyboard, field
from look import *

PAD = os.environ.get("RGDS_NOTES_PAD", "gpio-keys-control")
NAMES = {e.BTN_DPAD_UP: "up", e.BTN_DPAD_DOWN: "down", e.BTN_DPAD_LEFT: "left",
         e.BTN_DPAD_RIGHT: "right", e.BTN_EAST: "a", e.BTN_SOUTH: "b", e.BTN_NORTH: "x",
         e.BTN_WEST: "y", e.BTN_TL: "l1", e.BTN_TR: "r1", e.BTN_TL2: "l2", e.BTN_TR2: "r2",
         e.BTN_START: "start", e.BTN_SELECT: "select", e.KEY_HOME: "home"}
# The combo's buttons on the touch screen: (name, words, x, y, width, height)
SPOTS = [("l1", "L1", 67, 160, 150, 72), ("l2", "L2", 227, 160, 150, 72),
         ("r2", "R2", 641, 160, 150, 72), ("r1", "R1", 801, 160, 150, 72),
         ("up", "up", 173, 262, 100, 100), ("left", "left", 67, 368, 100, 100),
         ("right", "right", 279, 368, 100, 100), ("down", "down", 173, 474, 100, 100),
         ("x", "X", 745, 262, 100, 100), ("y", "Y", 639, 368, 100, 100),
         ("a", "A", 851, 368, 100, 100), ("b", "B", 745, 474, 100, 100),
         ("start", "Clear", 430, 382, 164, 72)]
PASSPHRASE = 700, 695, 300, 60
NEW, CHANGE = (49, 582, 300, 56), (369, 582, 300, 56)
LIST, ROW = 5, 96
PAUSE = 1.5                                                    # seconds without typing: save
SIZE, TALL, ACROSS, LINES = 32, 44, 55, 12                     # the text of a note
MOST = 200000
WRONG = re.compile("not it|weren't|Too short|wrong|isn't|already|but not")    # lines to show in gold


@functools.lru_cache(4096)
def wrap(line):
    """Where each row of a line starts, breaking after a space where there is one."""
    starts, at = [0], 0
    while len(line) - at > ACROSS:
        cut = line.rfind(" ", at, at + ACROSS) + 1
        at = cut if cut > at else at + ACROSS
        starts.append(at)
    return starts


def rows_of(text):
    """[(where it starts in the text, what it shows)]"""
    found, at = [], 0
    for line in text.split("\n"):
        starts = wrap(line)
        for a, b in zip(starts, [*starts[1:], len(line)]):
            found.append((at + a, line[a:b]))
        at += len(line) + 1
    return found


def row_of(rows, at):
    low, high = 0, len(rows) - 1
    while low < high:
        middle = (low + high + 1) // 2
        low, high = (middle, high) if rows[middle][0] <= at else (low, middle - 1)
    return low


class Pad:
    """The gamepad, taken from rgds-padmap while a combo is asked for and Notes is in front."""
    def __init__(self):
        self.want, self.pressed, self.wanted = False, collections.deque(), threading.Event()
        threading.Thread(target=self.listen, daemon=True).start()

    def take(self, want):
        self.want = want
        if want:
            self.wanted.set()

    def listen(self):
        pad, mine = None, False
        while True:
            if not self.want and not mine:
                self.wanted.wait()
                self.wanted.clear()
            try:
                if not pad:
                    pad = next((d for d in map(evdev.InputDevice, evdev.list_devices()) if d.name == PAD), None)
                    if not pad:
                        time.sleep(1)
                        continue
                if self.want and not mine and not pad.active_keys():   # else padmap would miss
                    pad.grab()                                         # the release
                    mine = True
                elif mine and not self.want:
                    mine = False
                    pad.ungrab()
                if select.select([pad], [], [], 0.05)[0]:
                    for ev in list(pad.read()):
                        if mine and self.want and ev.type == e.EV_KEY and ev.value == 1 and ev.code in NAMES:
                            self.pressed.append(NAMES[ev.code])
                            sdl.wake()
            except (OSError, SystemError) as err:   # evdev raises either
                print("notes: gamepad:", err, flush=True)
                pad, mine = None, False                        # it went away: look for it again
                time.sleep(1)


class Notes:
    def __init__(self, top, bottom):
        self.top, self.bottom, self.pad = top, bottom, Pad()
        self.focused, self.now, self.over = set(), status(), False
        self.key = None                                        # the notes' key, while unlocked
        self.note, self.trouble = None, ""                     # the open note: its name, its keyboard
                                                               # (with the text), and what's stored
        self.back_to = None                                    # the note to open again: (name, cursor)
        self.due, self.saving = None, threading.Lock()
        self.keys, self.got, self.first, self.at = None, [], 0, 0
        self.finished = collections.deque()                    # slow jobs that are done
        self.asked, self.slept = False, vault.asleep()
        self.held, wrong = vault.get_ready()
        if wrong:
            self.say("Notes can't open", wrong)
        else:
            self.unlock()

    # --- the kinds of screen -----------------------------------------------------------------

    def turn(self, screen, title="", line="", then=None, back=None):
        if self.keys:
            self.keys.close()
        self.screen, self.title, self.line, self.then, self.back = screen, title, line, then, back
        self.keys, self.got = None, []
        self.pad.pressed.clear()
        for w in (self.top, self.bottom):                      # L2 and R2 would move a window
            sdl.grab(w, True)

    def say(self, title, line):
        self.turn("say", title, line)

    def work(self, title, job, then):
        """Do something slow on a thread, then go on with what it returned."""
        self.turn("busy", title)

        def slow():
            try:
                found = job()
            except Exception as err:
                found = err
            self.finished.append((then, found))
            sdl.wake()
        threading.Thread(target=slow, daemon=True).start()

    def ask_combo(self, title, line, then, back, other=None):
        """then(4 presses); back(): given up; other(): the passphrase instead."""
        self.turn("combo", title, line, then, back)
        self.other = other

    def ask_text(self, title, line, then, back, secret=False, enter="ok", text="", most=80):
        self.turn("text", title, line, then, back)
        self.secret, self.hidden = secret, secret
        self.keys = Keyboard(self.bottom, text, enter, "Show" if secret else "", most)

    # --- unlocking ---------------------------------------------------------------------------

    def close(self):
        self.over = True

    def unlock(self, line="", typed=""):
        state = vault.sealed()
        if state:
            left = vault.TRIES - state["wrong"]
            if state["wrong"]:
                line = f"That's not it. {left} {'try' if left == 1 else 'tries'} left."
            self.ask_combo("Your notes are locked", line or "Press your combo.", self.try_combo, self.close,
                           self.ask_passphrase)
        elif not os.path.exists(vault.KEY):
            self.set_up()
        else:
            self.ask_passphrase(line, typed)

    def try_combo(self, combo):
        def then(key):
            if isinstance(key, Exception) or not key:
                self.unlock("" if vault.sealed() else f"{vault.TRIES} wrong combos, so the passphrase is needed.")
            else:
                self.opened(key)
        self.work("Checking...", lambda: vault.unseal(combo), then)

    def ask_passphrase(self, line="", typed=""):
        self.ask_text("Your passphrase", line or "The one for your notes.", self.try_passphrase,
                      self.unlock if vault.sealed() else self.close, True, "open", typed, 500)

    def try_passphrase(self, typed):
        def then(found):
            key, combo = (None, False) if isinstance(found, Exception) else found
            if not key:
                self.ask_passphrase("That's not it. Fix it or type it again, no limit.", typed)
            elif combo:
                self.opened(key)
            else:
                self.choose_combo(key, lambda: self.opened(key), self.close)
        self.work("Checking, a few seconds...", lambda: vault.open_key(typed), then)

    def set_up(self, line="Several words. Nobody can open your notes without it."):
        def chosen(first):
            if len(first) < vault.SHORTEST:
                self.set_up(f"Too short: at least {vault.SHORTEST} characters.")
                return
            self.ask_text("Type it once more", "To be sure.", lambda again: self.make(first, again),
                          self.set_up, True, "ok", "", 500)
        self.ask_text("Choose a passphrase", line, chosen, self.close, True, "ok", "", 500)

    def make(self, first, again):
        def then(key):
            if isinstance(key, Exception):
                self.say("That didn't work", str(key))
            else:
                self.choose_combo(key, lambda: self.opened(key), self.close)
        if first != again:
            self.set_up("Those two weren't the same. Start over.")
        else:
            self.work("Making your key...", lambda: vault.make_key(first), then)

    def choose_combo(self, key, then, back, line="They'll open your notes."):
        def twice(first):
            def same(again):
                if again != first:
                    self.choose_combo(key, then, back, "Those two weren't the same. Start over.")
                    return
                self.work("Saving the combo...", lambda: vault.set_combo(key, first), lambda bad: (
                    self.say("That didn't work", str(bad)) if bad else then()))
            self.ask_combo("The same again", "To be sure.", same, back)
        self.ask_combo(f"Choose {vault.PRESSES} presses", line, twice, back)

    def opened(self, key):
        if self.is_due():                                      # it went to sleep meanwhile
            self.asked, self.slept = False, vault.asleep()
            self.unlock()
            return
        self.key = key
        try:
            vault.rescue()
        except OSError as err:
            print("notes: rescue:", err, flush=True)
        name, at = self.back_to or (None, 0)
        self.back_to = None
        if name:
            self.open(name, at)
        else:
            self.list()

    def is_due(self):
        return self.asked or vault.asleep() - self.slept > 0.5

    def lock(self):
        """Hide it all first, then save, then forget."""
        if self.screen == "busy":                              # what comes after it looks again
            return
        self.asked, self.slept = False, vault.asleep()
        if not self.key:
            return
        note = self.note
        self.unlock()
        self.draw()
        if note:
            self.back_to = note.name, note.keys.at
            self.put_away()
        self.key = None
        wrap.cache_clear()

    # --- notes -------------------------------------------------------------------------------

    def list(self, at=None):
        self.names, self.note = vault.names(), None
        self.turn("list")
        self.at = self.names.index(at) if at in self.names else 0
        self.scroll()

    def scroll(self):
        if self.at < len(self.names):
            self.first = max(self.at - LIST + 1, min(self.at, self.first))
        self.first = max(0, min(len(self.names) - LIST, self.first))

    def new(self):
        def named(name):
            name = vault.clean(name)
            if name:
                self.open(name)
            else:
                self.list()
        self.ask_text("A new note", "What's it called?", named, self.list, enter="ok")

    def open(self, name, at=None):
        text = b""
        if os.path.exists(vault.path(name)):
            text = vault.decrypt(vault.path(name), self.key)
            if text is None:
                self.list(name)
                self.trouble = "Couldn't open that note. It's unchanged."
                return
        self.turn("write")
        text = text.decode(errors="surrogateescape")           # so odd bytes survive a save
        self.trouble, self.due, self.from_row = "", None, 0
        self.keys = Keyboard(self.bottom, text, "enter", "Lock", MOST)
        if at is not None:
            self.keys.at = min(at, len(text))
        self.note = types.SimpleNamespace(name=name, keys=self.keys, stored=text)

    def put_away(self):
        """Save and close the note. If the card won't have it, it waits in RAM."""
        note = self.note
        if note and not self.save():
            vault.spill(note.name, note.keys.text.encode(errors="surrogateescape"))
        self.note, self.trouble = None, ""

    def save(self):
        """While typing, this runs on a thread. True once what's typed is on the card."""
        note, ok = self.note, True                             # this one, even if another opens
        if not note:
            return True
        with self.saving:
            text = note.keys.text
            if text != note.stored:
                try:
                    vault.encrypt(vault.path(note.name), text.encode(errors="surrogateescape"))
                    note.stored, self.trouble = text, ""
                except OSError as err:
                    print("notes: save:", err, flush=True)
                    self.trouble, self.due, ok = "Couldn't save. Trying again.", time.monotonic() + 5, False
        sdl.wake()
        return ok

    def leave(self):
        """Back to the list, once it's saved."""
        if self.save():
            self.list(self.note.name)

    # --- buttons and touch -------------------------------------------------------------------

    def rest(self):
        """Seconds until something is due."""
        times = [t for t in (self.due if self.screen == "write" else None, self.keys and self.keys.next) if t]
        return max(0, min([10 - time.time() % 10, *(t - time.monotonic() for t in times)]))

    def tick(self):
        """What's due. True if there's something new to draw."""
        new = bool(self.keys and self.keys.tick())
        if new:
            self.changed()
        if self.screen == "write" and self.due and time.monotonic() >= self.due:
            self.due = None
            threading.Thread(target=self.save, daemon=True).start()
        if self.is_due():
            self.lock()
            new = True
        if status() != self.now:
            self.now, new = status(), True
        return new

    def changed(self):
        if self.screen == "write" and self.keys.text != self.note.stored:
            self.due = time.monotonic() + PAUSE

    def handle(self, got):
        kind = got[0]
        if kind == "window" and got[2] in (12, 13):            # the focus came or went
            (self.focused.add if got[2] == 12 else self.focused.discard)(got[1])
        elif kind == "woken":
            while self.finished:
                then, found = self.finished.popleft()
                then(found)
            while self.pad.pressed and self.screen == "combo":
                self.combo(self.pad.pressed.popleft())
        elif self.screen == "combo":
            self.handle_combo(got)
        elif self.screen == "say":
            if kind in ("key", "tap") or kind == "window" and got[2] == 14:
                self.close()
        elif self.screen == "list":
            self.handle_list(got)
        elif self.keys:
            said = self.keys.handle(got)
            if self.screen == "write":
                self.changed()
            if said:
                self.typed(said)

    def handle_combo(self, got):
        if got[0] == "window" and got[2] == 14:
            self.back()
        elif got[0] == "tap" and got[1] == self.bottom.id:     # keys come from the gamepad itself
            if inside(got, *START):
                self.back()
            elif self.other and inside(got, *PASSPHRASE):
                self.other()
            for name, _, *place in SPOTS:
                if self.screen == "combo" and inside(got, *place):
                    self.combo(name)
                    break

    def combo(self, name):
        if name == "home":                                     # sway can't hear it meanwhile
            s = sway.connect()
            for space in sway.HOME.values():
                sway.ask(s, 0, f"workspace {space}")
            sway.ask(s, 0, f"focus output {sway.BOTTOM}")
            s.close()
        elif name == "start":
            if not self.got:
                self.back()
            self.got = []
        elif name == "select":
            if self.other:
                self.other()
        elif len(self.got) < vault.PRESSES:
            self.got.append(name)
            if len(self.got) == vault.PRESSES:
                self.draw()
                self.then(self.got)

    def typed(self, said):
        if self.screen == "text":
            if said == "extra":
                self.hidden = not self.hidden
                self.keys.extra = "Show" if self.hidden else "Hide"
            elif said == "back":
                self.back()
            elif said == "enter" and self.keys.text.strip():
                self.then(self.keys.text)
        elif said == "enter":
            self.keys.insert("\n")
            self.changed()
        elif said == "extra":
            self.lock()
        elif said == "back":
            self.leave()
        elif said in ("lineup", "linedown"):
            rows = rows_of(self.keys.text)
            row = row_of(rows, self.keys.at)
            to = max(0, min(len(rows) - 1, row + (1 if said == "linedown" else -1)))
            start, words = rows[to]
            wrapped = to + 1 < len(rows) and rows[to + 1][0] == start + len(words)
            self.keys.at = start + min(self.keys.at - rows[row][0], len(words) - wrapped)

    def handle_list(self, got):
        count, kind, go = len(self.names), got[0], None
        if kind == "window" and got[2] == 14:
            self.close()
        elif kind == "key":
            self.trouble = ""
            key = got[1]
            if key == "b" and not got[2]:
                self.close()
            elif key == "x" and not got[2]:
                self.new()
            elif key == "down":
                self.at = min(count, self.at + 1) if self.at <= count else self.at
            elif key == "up":
                self.at = max(0, (count if self.at > count else self.at) - 1)
            elif key in ("left", "right") and self.at >= count:
                self.at = count + (key == "right")
            elif key == "a" and not got[2]:
                go = self.at
            self.scroll()
        elif kind == "tap" and got[1] == self.bottom.id:
            self.trouble = ""
            self.touch = got[3], self.first, False
            if inside(got, *START):
                self.close()
            elif inside(got, *NEW):
                go = count
            elif inside(got, *CHANGE):
                go = count + 1
        elif kind == "drag" and getattr(self, "touch", None):  # drag the list to see more of it
            from_y, first, moved = self.touch
            by = round((from_y - got[3]) / ROW)
            self.touch = from_y, first, moved or bool(by)
            self.first = max(0, min(count - LIST, first + by))
        elif kind == "lift" and getattr(self, "touch", None):
            (from_y, _, moved), self.touch = self.touch, None
            i = self.first + (from_y - 94) // ROW
            if not moved and 94 <= from_y < 94 + LIST * ROW and i < count:
                self.at = go = i
        if go is not None:
            self.at, self.touch = go, None
            if go < count:
                self.open(self.names[go])
            elif go == count:
                self.new()
            else:
                self.choose_combo(self.key, self.list, self.list)

    # --- drawing -----------------------------------------------------------------------------

    def draw(self):
        self.pad.take(self.screen == "combo" and bool(self.focused))
        clock, _, wifi, vpn, battery = self.now
        w = self.top
        ground(w, wall=self.screen != "write")
        strip(w, "notes", (clock, battery, vpn, wifi))
        getattr(self, "top_" + self.screen, self.top_say)(w)
        w.send()
        if self.keys:
            self.keys.draw()
            return
        w = self.bottom
        ground(w)
        getattr(self, "bottom_" + self.screen)(w)
        w.send()

    def top_say(self, w):
        window(w, 142, 150, 740, 480, "notes.exe", picture="notes")
        icon(w, 448, 240, "key", 128)
        w.text(512, 400, self.title, INK, 40, "middle")
        if self.screen == "combo":
            well(w, 182, 474, 660, 84)
            for i in range(vault.PRESSES):
                w.box(411 + i * 56, 499, 34, 34, FILL if i < len(self.got) else PAPER, LINE)
        w.text(512, 574 if self.screen == "combo" else 480, self.line, GOLD if WRONG.search(self.line) else SOFT,
               26, "middle")
        sticker(w, 22, 210, "cloud")
        sticker(w, 824, 112, "butterfly")
        sticker(w, 100, 604, "branch")

    def top_text(self, w):
        text = self.keys.text
        window(w, 24, 84, 970, 652, "notes.exe", picture="notes")
        w.text(64, 180, self.title, INK, 48)
        w.text(64, 262, self.line, GOLD if WRONG.search(self.line) else SOFT, 26)
        field(w, 64, 312, 890, 200, "•" * len(text) if self.hidden else text, self.keys.at)
        hint(w, 64, 540, "(L) (R) move the cursor", SOFT)

    def top_list(self, w):
        window(w, 24, 84, 970, 652, "notes.exe", picture="notes")
        well(w, 59, 181, 200, 200)
        icon(w, 95, 217, "key" if self.at > len(self.names) else "notes", 128)
        name, line = "", ""
        if self.at < len(self.names):
            name = self.names[self.at]
            line = "Changed " + time.strftime("%-d %b, %H:%M", time.localtime(os.stat(vault.path(name)).st_mtime))
        elif self.at == len(self.names):
            name, line = "New note", "A opens the keyboard to name it."
        else:
            name, line = "Change combo", "Pick 4 new presses."
        w.text(295, 208, name if len(name) < 25 else name[:24] + "…", INK, 48)
        w.text(295, 276, line, INK, 30)
        w.text(295, 326, self.trouble or f"{len(self.names)} {'note' if len(self.names) == 1 else 'notes'}",
               GOLD if self.trouble else SOFT, 30)

    def top_write(self, w):
        window(w, 24, 80, 970, 658, self.note.name if len(self.note.name) < 35 else self.note.name[:34] + "…",
               picture="notes")
        w.text(974, 94, self.trouble or ("saved" if self.keys.text == self.note.stored else "..."),
               TITLEINK, 28, "right")
        rows = rows_of(self.keys.text)
        row = row_of(rows, self.keys.at)
        self.from_row = max(row - LINES + 1, min(row, self.from_row), 0)
        for i, (start, words) in enumerate(rows[self.from_row:self.from_row + LINES]):
            words = "".join(c if c.isprintable() else " " for c in words)
            w.text(64, 152 + i * TALL, words, INK, SIZE, mono=True)
        if len(rows) < 11:                                      # it would cover a longer note
            sticker(w, 860, 602, "bunny", 128)
        words = rows[row][1]
        w.fill(62 + w.wide(words[:self.keys.at - rows[row][0]], SIZE, words), 152 + (row - self.from_row) * TALL, 4, 40, RING)
        hint(w, 64, 690, "(L1) (R1) letters   (L2) (R2) lines", SOFT)
        if len(rows) > LINES:
            w.text(954, 690, f"line {row + 1} of {len(rows)}", SOFT, 26, "right")

    def bottom_say(self, w):
        window(w, 24, 20, 970, 632, "your notes", picture="notes")
        taskbar(w, "Close", ())

    def bottom_busy(self, w):
        window(w, 24, 20, 970, 632, "your notes", picture="notes")
        w.text(512, 310, "One moment...", SOFT, 32, "middle")

    def bottom_combo(self, w):
        window(w, 24, 20, 970, 632, "unlock" if self.title.endswith("locked") else "combo", True, "shield")
        sticker(w, 886, 0, "bear")
        sticker(w, 448, 488, "plant", 128)
        w.text(512, 98, "Use the real buttons, or tap these.", SOFT, 30, "middle")
        for _, words, x, y, width, height in SPOTS:
            button(w, x, y, width, height)
            w.text(x + width // 2, y + height // 2 - 19, words, INK, 30, "middle")
        taskbar(w, "Close", ())
        if self.other:
            button(w, *PASSPHRASE)
            w.text(850, 707, "Use passphrase", INK, 30, "middle")

    def bottom_list(self, w):
        window(w, 24, 20, 970, 632, "your notes", picture="notes")
        sticker(w, 886, 0, "bear")
        count = len(self.names)
        if count > LIST:
            w.text(872, 34, f"{self.first + 1}-{min(count, self.first + LIST)} of {count}", TITLEINK, 28, "right")
        if not count:
            w.text(59, 120, "Nothing here yet.", SOFT, 32)
        for i, name in enumerate(self.names[self.first:self.first + LIST]):
            on = self.first + i == self.at
            button(w, 49, 94 + i * ROW, 920, 84, on)
            icon(w, 63, 104 + i * ROW, "notes", 64)
            w.text(147, 116 + i * ROW, name if len(name) < 42 else name[:41] + "…", INK)
        for i, (place, words) in enumerate(((NEW, "New note"), (CHANGE, "Change combo"))):
            on = self.at == count + i
            button(w, *place, on)
            w.text(place[0] + 150, place[1] + 10, words, INK, 30, "middle")
        taskbar(w, "Home", (("(X)", "new"), ("(A)", "open"), ("(B)", "back")))


def main():
    sdl.start("notes")
    (tx, ty), (bx, by) = sorted(sdl.screens(), key=lambda at: at[1])[:2]
    top, bottom = sdl.Window("Notes, top", tx, ty), sdl.Window("Notes, keys", bx, by)
    sdl.S.SDL_RaiseWindow(bottom.win)
    heard, w = os.pipe()                                       # the signal reaches a waiting SDL
    os.set_blocking(w, False)                                  # through a thread
    signal.set_wakeup_fd(w, warn_on_full_buffer=False)
    notes = Notes(top, bottom)

    def ask(*_):
        notes.asked = True
    signal.signal(signal.SIGUSR1, ask)

    def pass_on():
        while os.read(heard, 64):
            sdl.wake()
    threading.Thread(target=pass_on, daemon=True).start()
    notes.draw()
    while not notes.over:
        got = sdl.event(1000 * notes.rest())
        if got and got[0] == "quit":
            break
        new = notes.tick()
        new = themed() or new
        if got and got[0] != "other":
            notes.handle(got)
            new = new or not (notes.keys and got[0] in ("drag", "lift"))
        if new and not notes.over:
            notes.draw()
    notes.put_away()


main()
