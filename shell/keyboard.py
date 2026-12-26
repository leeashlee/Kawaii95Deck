"""The on-screen keyboard: fills the bottom screen, types by touch or with the D-pad.

A types the picked key, X is Shift (once: the next letter; twice: stays on), Y a space, B deletes,
and goes back once there's nothing left; held, it goes back at once. L1 and R1 move the cursor.
Whoever opens it draws the text on the top screen, and closes it when handle() says so.
"""
import time
import sdl
from look import *

LETTERS = "1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"
SIGNS = "1234567890", "!@#$%^&*()", "-_=+[]{};:", "'\"/\\|<>?`~"   # with , and . all that ASCII has
LEFT, TOP, WIDTH, HEIGHT, GAP = 47, 122, 924, 88, 10
HOLD, AGAIN = 0.45, 0.08                                       # Delete held by touch (seconds)
MOST = 4000                                                    # characters


class Keyboard:
    def __init__(self, window, text="", enter="enter", extra="", most=MOST):
        """enter: the word on the Enter key; extra: a second button on the line below."""
        self.window, self.text, self.at, self.most = window, text, len(text), most
        self.enter, self.extra = enter, extra
        self.signs, self.shift = False, 0                      # shift: 1 for one letter, 2 stays on
        self.row, self.key, self.goal = 1, 0, None
        self.next = None                                       # when a held Delete deletes again
        self.places = self.arrange()
        sdl.grab(window, True)                                 # or Y would open the app menu

    def close(self):
        sdl.grab(self.window, False)

    def arrange(self):
        """[[(key, x, y, width, height)]], the last row being the buttons on the line below."""
        a, b, c, d = SIGNS if self.signs else LETTERS
        rows = [[(k, 1) for k in a], [(k, 1) for k in b], [(k, 1) for k in c],
                [(k, 1) for k in d] + [("del", 1.5)],
                [("signs", 1.6), (",", 1), ("space", 5), (".", 1), ("enter", 1.8)]]
        if not self.signs:
            rows[3].insert(0, ("shift", 1.5))
        found = []
        for r, row in enumerate(rows):
            inset = 44 if len(row) == 9 and r == 2 else 0
            room = WIDTH - 2 * inset - 8 * (len(row) - 1)
            total, x, line = sum(share for _, share in row), LEFT + inset, []
            for key, share in row:
                width = room * share / total
                line.append((key, round(x), TOP + r * (HEIGHT + GAP), round(width), HEIGHT))
                x += width + 8
            found.append(line)
        found.append([("back", *START)] + ([("extra", START[0] + 156, *START[1:])] if self.extra else []))
        return found

    # --- typing ------------------------------------------------------------------------------

    def insert(self, words):
        if len(self.text) + len(words) <= self.most:
            self.text = self.text[:self.at] + words + self.text[self.at:]
            self.at += len(words)

    def delete(self):
        if self.at:
            self.text = self.text[:self.at - 1] + self.text[self.at:]
            self.at -= 1

    def press(self, key):
        """Returns "enter", "back" or "extra" for whoever opened the keyboard, or None. (L2 and R2
        are theirs too: button() returns "lineup" or "linedown".)"""
        if key in ("enter", "back", "extra"):
            return key
        if key == "shift":
            self.shift = 0 if self.signs else (self.shift + 1) % 3
        elif key == "signs":
            self.signs, self.shift = not self.signs, 0
            self.places = self.arrange()
        elif key == "del":
            self.delete()
        elif key == "space":
            self.insert(" ")
        else:
            self.insert(key.upper() if self.shift else key)
            if self.shift == 1 and key.isalpha():
                self.shift = 0
        return None

    # --- buttons and touch -------------------------------------------------------------------

    def middle(self, row, key):
        return self.places[row][key][1] + self.places[row][key][3] / 2

    def handle(self, got):
        kind = got[0]
        if kind == "window":                                   # B held asks a window to close
            return "back" if got[2] == 14 else None
        if kind == "key":
            self.next = None
            return self.button(got[1], got[2])
        if got[1] != self.window.id:
            return None
        if kind == "tap":
            self.next = None
            for r, row in enumerate(self.places):
                for k, (key, x, y, width, height) in enumerate(row):
                    if inside(got, x - 4, y - GAP // 2, width + 8, height + GAP):   # no gaps to miss
                        self.row, self.key, self.goal = r, k, None
                        if key == "del":
                            self.next = time.monotonic() + HOLD
                        return self.press(key)
        elif kind == "lift":
            self.next = None
        return None

    def button(self, key, held):
        if key == "a":
            here = self.places[self.row][self.key][0]
            return self.press(here) if not held or here == "del" else None
        if key in ("left", "right"):
            self.key = (self.key + (1 if key == "right" else -1)) % len(self.places[self.row])
            self.goal = None
        elif key in ("up", "down"):
            if self.goal is None:                              # straight up and down, past wide keys
                self.goal = self.middle(self.row, self.key)
            self.row = max(0, min(len(self.places) - 1, self.row + (1 if key == "down" else -1)))
            self.key = min(range(len(self.places[self.row])),
                           key=lambda k: abs(self.middle(self.row, k) - self.goal))
        elif key == "tab":
            self.at = min(len(self.text), self.at + 1)
        elif key == "backtab":
            self.at = max(0, self.at - 1)
        elif key in ("lineup", "linedown"):
            return key
        elif held:
            return None
        elif key == "b":
            if not self.text:
                return "back"
            self.delete()
        elif key == "x":
            self.press("shift")
        elif key == "y":
            self.press("space")
        return None

    def tick(self):
        """Delete again while it's held. True if it did."""
        if self.next is None or time.monotonic() < self.next:
            return False
        self.next = time.monotonic() + AGAIN
        self.delete()
        return True

    # --- drawing -----------------------------------------------------------------------------

    def draw(self):
        w = self.window
        ground(w)
        window(w, 24, 20, 970, 632, "keyboard", True, "terminal")
        sticker(w, 886, 0, "duck")
        taskbar(w, "Back", (("(X)", "shift"), ("(Y)", "space"), ("(B)", "delete")))
        words = {"shift": ("shift", "Shift", "SHIFT")[self.shift], "signs": "abc" if self.signs else "#*[ ]",
                 "enter": self.enter, "back": "Back", "extra": self.extra}
        for r, row in enumerate(self.places):
            for k, (key, x, y, width, height) in enumerate(row):
                on = (r, k) == (self.row, self.key)
                lit = on or key == "shift" and self.shift
                w.box(x, y, width, height, SEL if lit else WELL if len(key) > 1 else PAPER, LINE)
                edges(w, x, y, width, height, *((LOW, HI) if lit else (HI, LOW)))
                if on:
                    ring(w, x, y, width, height)
                if len(key) > 1:
                    w.text(x + width // 2, y + (height - 38) // 2, words.get(key, key),
                           GOLD if key == "shift" and self.shift else INK, 32, "middle")
                else:
                    w.text(x + width // 2, y + 18, key.upper() if self.shift else key, INK, 42, "middle", mono=True)
        w.send()


def field(w, x, y, width, height, text, at, size=40):
    """Text being typed, in a well, with the cursor. Shows the lines around the cursor."""
    well(w, x, y, width, height)
    step = w.text(0, -100, "0" * 20, INK, size, mono=True) / 20    # drawn out of sight, to measure
    tall, across = 54, int((width - 48) / step)
    line, column = divmod(at, across)
    first = max(0, line - (height - 32) // tall + 1)
    for i in range((height - 32) // tall):
        w.text(x + 24, y + 16 + i * tall, text[(first + i) * across:(first + i + 1) * across], INK, size, mono=True)
    shown = text[line * across:(line + 1) * across]
    w.fill(x + 22 + w.wide(shown[:column], size, shown), y + 16 + (line - first) * tall, 4, size + 6, RING)
