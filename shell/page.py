#!/usr/bin/python3 -I
"""The page itself, on the top screen: WebKit, told what to do by web.py.

Reads lines of JSON, [what, ...], and writes back lines of JSON: {"state": ...} and so on. It ends
when web.py does. Cookies and the rest are kept in memory only, and go when it ends. Sound and video
in pages are off: they took more memory than the handheld has.
"""
import json, os, re, sys
import gi
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit

# As a phone: sites send it pages made for a small screen, which are lighter too.
AGENT = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 "
         "(KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1")
# Ads and trackers, by the name before the last dot.
ADS = """doubleclick googlesyndication googletagmanager googletagservices google-analytics googleadservices
adservice taboola outbrain criteo adnxs rubiconproject pubmatic amazon-adsystem scorecardresearch chartbeat
hotjar permutive teads smartadserver openx casalemedia moatads cxense clarity quantserve adsrvr bidswitch
3lift sharethrough indexww adform yieldmo facebook connatix primis spotim""".split()
MEMORY = 500                                                   # MB, for the page

# Runs beside the page's own scripts, out of their sight, and also when they're off.
HELPER = r"""
globalThis.rgds ??= {
  all: [], on: null, box: null, scripts: true,
  find() {
    const found = [], same = new Map(), W = innerWidth, H = innerHeight;
    for (const e of document.querySelectorAll("a[href],button,input:not([type=hidden]),textarea,select,summary,[role=button]")) {
      if (!this.scripts && !e.form && e.matches("button,[role=button]")) continue;   // it does nothing without
      const r = e.getBoundingClientRect();
      if (r.width < 12 || r.height < 10 || r.bottom < 12 || r.top > H - 12 || r.right < 6 || r.left > W - 6) continue;
      const x = (Math.max(r.left, 0) + Math.min(r.right, W)) / 2, y = (Math.max(r.top, 0) + Math.min(r.bottom, H)) / 2;
      const top = document.elementFromPoint(x, y);
      if (!top || !(e.contains(top) || top.contains(e))) continue;
      const typed = this.typed(e);
      let words = e.matches("select") ? e.selectedOptions[0]?.text || e.name : typed || e.matches("input") ? (e.value || e.placeholder || e.ariaLabel || e.name || e.type)
        : (e.innerText || "").trim() || e.ariaLabel || e.title || e.querySelector("img[alt]")?.alt || "";
      words = String(words).replace(/\s+/g, " ").trim().slice(0, 160);
      const old = e.href && same.get(e.href);
      if (old) {                                    // a picture and a headline with one address
        if (words.length > old.words.length) old.words = words;
        continue;
      }
      const one = {e, words, typed, top: r.top};
      if (e.href) same.set(e.href, one);
      found.push(one);
    }
    for (const f of found) f.words ||= decodeURIComponent((f.e.href || "").split(/[?#]/)[0].split("/").filter(Boolean).pop() || "(no name)").slice(0, 60);
    return this.all = found;
  },
  typed(e) {
    return e.matches("textarea") || e.matches("input") && !/^(button|submit|reset|checkbox|radio|image|file|range|color)$/.test(e.type);
  },
  mark() {
    if (!this.box) {
      this.box = document.createElement("div");
      this.box.style.cssText = "all:initial;position:absolute;pointer-events:none;z-index:2147483647;box-sizing:border-box;border-radius:6px";
    }
    if (!this.box.isConnected) document.documentElement.append(this.box);
    const r = this.on?.isConnected && this.on.getBoundingClientRect();
    this.box.style.display = r ? "block" : "none";
    if (r) Object.assign(this.box.style, {left: r.left + scrollX - 5 + "px", top: r.top + scrollY - 5 + "px",
      width: r.width + 10 + "px", height: r.height + 10 + "px", border: "4px dashed " + this.color, background: this.color + "22"});
  },
  look() {
    this.find();
    if (this.on && !this.all.some(f => f.e === this.on))          // its twin, or what's in view
      this.on = this.all.find(f => f.e.href && f.e.href === this.on.href)?.e || null;
    this.mark();
    const at = this.all.findIndex(f => f.e === this.on), high = document.documentElement.scrollHeight;
    return JSON.stringify({links: this.all.map(f => [f.words, f.typed]), on: at, title: document.title,
      part: high > innerHeight + 4 ? scrollY / (high - innerHeight) : 0, ends: scrollY + innerHeight >= high - 4,
      full: (document.body?.innerText || "").length > 40});
  },
  by(part) {                                        // scroll by a part of the screen
    this.on = null;
    scrollBy({top: part * innerHeight, behavior: "instant"});
    return this.look();
  },
  step(way) {                                       // to the next link, or on when there's none in view
    this.find();
    const at = this.all.findIndex(f => f.e === this.on);
    let next = at < 0 ? (way > 0 ? this.all.find(f => f.top > 70) : this.all.findLast(f => f.top > 70)) : this.all[at + way];
    if (!next) {
      const old = this.on, from = scrollY;
      scrollBy({top: way * .6 * innerHeight, behavior: "instant"});
      if (scrollY !== from) {
        this.find();
        const side = way > 0 ? Node.DOCUMENT_POSITION_FOLLOWING : Node.DOCUMENT_POSITION_PRECEDING;
        const list = way > 0 ? this.all : this.all.toReversed();
        next = old && list.find(f => old.compareDocumentPosition(f.e) & side);
        this.on = null;
      }
    }
    if (next) {
      this.on = next.e;
      const r = this.on.getBoundingClientRect();
      if (r.height < innerHeight && (r.top < 60 || r.bottom > innerHeight - 10))
        scrollBy({top: r.top < 60 ? r.top - 90 : r.bottom - innerHeight + 30, behavior: "instant"});
    }
    return this.look();
  },
  press(i) {
    const f = i < 0 ? this.all.find(f => f.e === this.on) : this.all[i];
    if (!f?.e.isConnected) return this.look();
    this.on = f.e;
    this.mark();
    if (f.typed) return JSON.stringify({type: f.e.value || "", what: f.e.placeholder || f.e.ariaLabel || f.e.name || "", secret: f.e.type === "password"});
    if (f.e.matches("select")) {
      f.e.selectedIndex = (f.e.selectedIndex + 1) % f.e.options.length;
      f.e.dispatchEvent(new Event("change", {bubbles: true}));
    } else {
      if (!this.scripts && /^https?:/.test(f.e.href || "")) return JSON.stringify({go: f.e.href});
      if (f.e.target) f.e.removeAttribute("target");
      f.e.click();
    }
    return this.look();
  },
  put(words) {                                      // into the field that's on, and send its form
    const e = this.on;
    if (!e?.isConnected) return this.look();
    const kind = e.matches("textarea") ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(kind.prototype, "value").set.call(e, words);
    for (const n of ["input", "change"]) e.dispatchEvent(new Event(n, {bubbles: true}));
    if (e.form && !e.matches("textarea") && [...e.form.elements].filter(x => this.typed(x) && x.type !== "hidden").length < 2) e.form.requestSubmit();
    return this.look();
  },
};
"""


def say(**what):
    try:
        print(json.dumps(what), flush=True)
    except OSError:                                            # web.py ended
        os._exit(0)


def host(address):
    found = re.match(r"https?://(?:www\.|m\.)?([^/:?#]+)", address or "")
    return found[1].lower() if found else ""


class Page:
    def __init__(self, app):
        self.colors, self.scripts, self.full, self.waits, self.later = {}, set(), False, 0, 0
        self.shown, self.broken = "", ""                    # the page that's there, the address that didn't open
        pressure = WebKit.MemoryPressureSettings()
        pressure.set_memory_limit(MEMORY)
        pressure.set_strict_threshold(.85)                     # tidying up any sooner makes it crawl
        pressure.set_conservative_threshold(.7)
        context = WebKit.WebContext(memory_pressure_settings=pressure)
        context.set_cache_model(WebKit.CacheModel.DOCUMENT_VIEWER)
        session = WebKit.NetworkSession.new_ephemeral()
        session.connect("download-started", self.download)
        self.content = WebKit.UserContentManager()
        # This also keeps the helper's own world: without a script in it, WebKit forgets it between calls.
        self.content.add_script(WebKit.UserScript.new_for_world(
            HELPER, WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, "rgds", None, None))
        self.view = v = WebKit.WebView(web_context=context, network_session=session, user_content_manager=self.content)
        s = v.get_settings()
        s.set_user_agent(AGENT)
        s.set_enable_webgl(False)
        s.set_enable_page_cache(False)
        s.set_enable_media(False)
        s.set_enable_mediasource(False)
        s.set_enable_webaudio(False)
        s.set_javascript_can_open_windows_automatically(False)
        s.set_enable_smooth_scrolling(False)
        v.connect("load-changed", self.load)
        v.connect("load-failed", self.failed)
        v.connect("web-process-terminated", self.ended)
        v.connect("decide-policy", self.policy)
        v.connect("script-dialog", lambda *a: True)            # alerts would wait for a click for ever
        v.connect("notify::estimated-load-progress", lambda *a: say(progress=v.get_estimated_load_progress()))
        # Over the page until there's something on it, or it's a white screen for half a minute.
        self.words = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, hexpand=True, vexpand=True)
        self.words.set_name("words")
        over = Gtk.Overlay(child=v)
        over.add_overlay(self.words)
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css, 800)
        self.window = Gtk.ApplicationWindow(application=app, title="Web page", child=over, decorated=False)
        self.window.connect("notify::is-active", lambda w, p: w.is_active() and say(focus=True))
        app.hold()
        self.store = WebKit.UserContentFilterStore(path=os.path.join(GLib.get_user_cache_dir(), "rgds-web"))
        rules = [{"trigger": {"url-filter": rf"^https?://([^/]*\.)?{name}\.", "load-type": ["third-party"]},
                  "action": {"type": "block"}} for name in ADS]
        self.store.save("ads", GLib.Bytes.new(json.dumps(rules).encode()), None, self.ready)

    def ready(self, store, result):
        try:
            self.content.add_filter(store.save_finish(result))
        except GLib.Error as err:
            print("ads:", err.message, file=sys.stderr, flush=True)
        GLib.io_add_watch(GLib.IOChannel.unix_new(0), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP, self.told)
        self.rest = b""
        say(ready=True)

    # --- what web.py asks ----------------------------------------------------------------------

    def told(self, *_):
        got = os.read(0, 65536)
        if not got:
            self.view.terminate_web_process()
            os._exit(0)
        *lines, self.rest = (self.rest + got).split(b"\n")
        for line in lines:
            what, *more = json.loads(line)
            getattr(self, "do_" + what)(*more)
        return True

    def do_look_like(self, colors):
        self.colors = colors
        self.css.load_from_string("#words { background: %(ground)s; color: %(ink)s; font: 32px DotGothic16; padding: 60px; }" % colors)

    def do_open(self, address, name, scripts):
        self.scripts = set(scripts)
        self.words.set_text(f"Opening {name}...")
        self.cover()
        self.allow(address)
        self.view.load_uri(address)
        self.window.present()

    def do_scripts(self, scripts):
        self.scripts = set(scripts)
        self.allow(self.view.get_uri())
        self.cover()
        self.view.load_uri(self.broken) if self.broken else self.view.reload_bypass_cache()

    def do_reload(self):
        self.cover()
        self.view.load_uri(self.broken) if self.broken else self.view.reload()

    def do_back(self):
        self.view.stop_loading()
        if self.broken:                                        # the page before it is still there
            self.broken = ""
            self.words.set_visible(False)
            say(state="done", address=self.shown, back=self.view.can_go_back())
            self.soon()
        elif self.view.can_go_back():
            self.view.go_back()

    def do_stop(self):
        self.view.stop_loading()

    def do_size(self, size):
        self.view.set_zoom_level(size)
        self.soon()

    def do_show(self, on):
        self.window.set_visible(on)
        if on:
            self.soon()

    def do_close(self):
        """The page is done with: its memory comes back at once."""
        self.window.set_visible(False)
        self.view.stop_loading()
        self.closing, self.shown = True, ""
        self.view.terminate_web_process()

    def do_by(self, part):
        self.run(f"rgds.by({float(part)})")

    def do_step(self, way):
        self.run(f"rgds.step({int(way)})")

    def do_press(self, i):
        self.run(f"rgds.press({int(i)})")
        self.soon()

    def do_put(self, words):
        self.run(f"rgds.put({json.dumps(words)})")
        self.soon()

    # --- the page --------------------------------------------------------------------------------

    def cover(self):
        self.full = False
        self.words.set_visible(True)

    def allow(self, address):
        """The page's own scripts, only for the sites that were chosen."""
        name = host(address)
        on = any(name == s or name.endswith("." + s) for s in self.scripts)
        if self.view.get_settings().get_enable_javascript_markup() != on:
            self.view.get_settings().set_enable_javascript_markup(on)

    def policy(self, view, decision, kind):
        if kind == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:
            address = decision.get_navigation_action().get_request().get_uri()
            decision.ignore()
            if decision.get_navigation_action().is_user_gesture() and host(address):
                self.view.load_uri(address)
            return True
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            action = decision.get_navigation_action()
            address = action.get_request().get_uri()
            if not re.match(r"(https?|about|data|blob):", address):   # an app's address, such as whatsapp:
                decision.ignore()
                return True
        return False

    def load(self, view, event):
        address = view.get_uri() or ""
        if event in (WebKit.LoadEvent.STARTED, WebKit.LoadEvent.REDIRECTED):
            self.allow(address)
        if event == WebKit.LoadEvent.STARTED:
            self.closing, self.broken = False, ""
        if event == WebKit.LoadEvent.COMMITTED:
            self.shown = address
            self.soon()
        if self.broken:
            return
        name = {0: "start", 1: "start", 2: "open", 3: "done"}[int(event)]
        say(state=name, address=address, back=view.can_go_back())
        if name == "done":
            self.look()

    def failed(self, view, event, address, err):
        if err.matches(WebKit.NetworkError.quark(), WebKit.NetworkError.CANCELLED) or err.matches(WebKit.PolicyError.quark(), 102):
            return False
        self.words.set_text("This page didn't open.\n\n" + err.message)
        self.words.set_visible(True)
        self.broken = address
        say(trouble=err.message, back=bool(self.shown))
        return True

    def ended(self, view, why):
        self.waits = 0
        if getattr(self, "closing", False):
            return
        heavy = why == WebKit.WebProcessTerminationReason.EXCEEDED_MEMORY_LIMIT
        self.words.set_text("This page was too heavy for the handheld." if heavy else "This page stopped working.")
        self.words.set_visible(True)
        say(trouble="It was too heavy." if heavy else "The page stopped.", ended=True)

    def download(self, session, download):
        download.cancel()
        say(note="Downloads aren't supported yet.")

    def soon(self):
        """Look again in a moment, and then less often. Pages with scripts may go on changing."""
        if self.later:
            GLib.source_remove(self.later)
        self.gap = .6

        def again():
            self.later = 0
            if self.window.get_visible():
                self.look()
                self.gap *= 1.5
                if self.gap < 9 or self.view.is_loading() or self.view.get_settings().get_enable_javascript_markup():
                    self.later = GLib.timeout_add(int(1000 * min(4, self.gap)), again)
            return False
        self.later = GLib.timeout_add(500, again)

    def look(self):
        if not self.waits:                                     # one at a time, on a page that's busy
            self.run("rgds.look()")

    def run(self, call):
        if self.broken:
            return
        self.waits += 1
        scripts = json.dumps(self.view.get_settings().get_enable_javascript_markup())
        color = json.dumps(self.colors.get("ring", "#ea9a97"))

        def then(view, result):
            self.waits = max(0, self.waits - 1)
            try:
                got = json.loads(view.evaluate_javascript_finish(result).to_string())
            except (GLib.Error, ValueError):                   # it went to another page meanwhile
                return
            if "go" in got:
                self.view.load_uri(got["go"])
                return
            if got.get("full") and not self.full:
                self.full = True
                self.words.set_visible(False)
            say(**({"typing": got} if "type" in got else {"look": got}))
        self.view.evaluate_javascript(HELPER + f"rgds.color={color};rgds.scripts={scripts};{call}", -1, "rgds", None, None, then)


app = Gtk.Application(application_id="rgds.page", flags=Gio.ApplicationFlags.NON_UNIQUE)
app.connect("activate", lambda a: setattr(a, "page", Page(a)))
app.run([])
