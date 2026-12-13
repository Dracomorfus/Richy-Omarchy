"""GTK desktop for Android control and private touch-enabled web previews."""

import math
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
import android
import performance
from core import PROFILES, RESULTS, PhoneError, screenshot, web_url
from gi.repository import Gdk, Gio, GLib, Gtk
from web import Browser

STYLE = b"""
window { background:#15191f; color:#e9edf2; font-family: 'Inter',sans-serif; }
.panel { background:#21272f; border-right:1px solid #353c47; padding:22px 18px 16px; }
.brand { font-size:21px; font-weight:800; letter-spacing:-.7px; }
.mint { color:#99e4c4; }
.small { font-weight:700; font-size:10px; letter-spacing:1.3px; color:#9faebf; }
.note {color:#afbbca;font-size:12px;}
button, entry, dropdown { border-radius:10px; min-height:34px; background:#303844;
 color:#eef3f9; border:0; box-shadow:none; font-size:13px; }
button { padding:2px 11px; }
button:hover {background:#404d5c;}
button:active {background:#536878;}
button:disabled {opacity:.45;}
button.on {background:#ace6ca;color:#122b24;font-weight:bold;}
entry { padding:2px 12px; }
.screen {background:#080a0e;border:5px solid #080a0e;border-radius:17px;outline:1px solid #525d6b;}
.tray {padding:15px 24px; background:#1b2027; border-top:1px solid #303945;}
.stage {background:radial-gradient(ellipse at center,#2b3842,#15191f);}
"""


def box(vertical=False, spacing=8):
    return Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=spacing
    )


def label(text, style=None):
    w = Gtk.Label(label=text, xalign=0)
    if style:
        w.add_css_class(style)
    return w


def button(text, callback, tooltip=None):
    w = Gtk.Button(label=text)
    w.connect("clicked", lambda _: callback())
    if tooltip:
        w.set_tooltip_text(tooltip)
    return w


def coordinates(x, y, width, height, pixels):
    pw, ph = pixels
    scale = min(width / pw, height / ph)
    if scale <= 0:
        return None
    u = (x - (width - pw * scale) / 2) / scale
    v = (y - (height - ph * scale) / 2) / scale
    if 0 <= u < pw and 0 <= v < ph:
        return int(u), int(v)


class Studio:
    def __init__(self, app, args):
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.phone = ExitStack()
        self.attached = False
        self.busy = self.closed = self.refreshing = False
        self.last_poll = 0.0
        self.browser = self.data = self.pixels = None
        self.profile = args.profile
        self.landscape = args.landscape
        self.android_landscape = args.android and args.landscape
        self.mode = "android" if args.android else "web"
        self.connected = False
        self.win = Gtk.ApplicationWindow(
            application=app, title="Richy Phone", default_width=920, default_height=650
        )
        self.win.connect("close-request", self.close)
        css = Gtk.CssProvider()
        css.load_from_data(STYLE)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        root = box(spacing=0)
        self.win.set_child(root)
        panel = box(True, 10)
        panel.add_css_class("panel")
        panel.set_size_request(238, -1)
        root.append(panel)
        brand = box()
        brand.append(label("◉", "mint"))
        brand.append(label("Richy Phone", "brand"))
        panel.append(brand)
        self.status = label("Starting…", "note")
        self.status.set_max_width_chars(27)
        self.status.set_wrap(True)
        self.status.set_lines(4)
        panel.append(self.status)

        def section(title):
            header = label(title, "small")
            header.set_margin_top(10)
            panel.append(header)

        section("ENGINE")
        modes = box()
        modes.set_homogeneous(True)
        self.web_btn = button("Web", lambda: self.switch("web"))
        self.android_btn = button("Android", lambda: self.switch("android"))
        modes.append(self.web_btn)
        modes.append(self.android_btn)
        panel.append(modes)
        section("DEVICE")
        self.profiles = list(PROFILES)
        self.profile_picker = Gtk.DropDown.new_from_strings(
            [f"{k.title()}   {p['width']} × {p['height']}" for k, p in PROFILES.items()]
        )
        self.profile_picker.set_selected(self.profiles.index(self.profile))
        self.profile_picker.connect("notify::selected", self.choose)
        panel.append(self.profile_picker)
        panel.append(button("Rotate", self.rotate, "Switch portrait and landscape"))
        section("CONTROLS")
        keys = box()
        keys.set_homogeneous(True)
        self.back = button("Back", lambda: self.key("back"))
        self.home = button("Home", self.go_home)
        self.recent = button("Apps", lambda: self.key("recent"), "Recent apps")
        for key in (self.back, self.home, self.recent):
            keys.append(key)
        panel.append(keys)
        self.take = button("Save screenshot", self.save)
        panel.append(self.take)
        self.folder = button("Open captures", self.captures)
        panel.append(self.folder)
        self.stop = button("Stop Android", self.shutdown)
        panel.append(self.stop)
        spacer = box()
        spacer.set_vexpand(True)
        panel.append(spacer)
        self.tip = label("", "note")
        self.tip.set_wrap(True)
        self.tip.set_max_width_chars(28)
        panel.append(self.tip)
        main = box(True, 0)
        main.set_hexpand(True)
        root.append(main)
        bar = box()
        bar.set_margin_top(14)
        bar.set_margin_bottom(14)
        bar.set_margin_start(18)
        bar.set_margin_end(18)
        self.entry = Gtk.Entry(hexpand=True, text=args.url, placeholder_text="https://example.org")
        self.entry.connect("activate", lambda _: self.go())
        bar.append(self.entry)
        self.go_btn = button("Go", self.go)
        self.go_btn.add_css_class("on")
        bar.append(self.go_btn)
        self.apk = button("Install APK…", self.select_apk)
        bar.append(self.apk)
        main.append(bar)
        stage = box(True, 6)
        stage.add_css_class("stage")
        stage.set_vexpand(True)
        self.frame = Gtk.AspectFrame(ratio=0.47, obey_child=False, vexpand=True, hexpand=True)
        for edge in ("top", "bottom", "start", "end"):
            getattr(self.frame, "set_margin_" + edge)(16)
        self.picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN)
        self.picture.set_size_request(116, 135)
        self.picture.add_css_class("screen")
        self.picture.set_cursor_from_name("pointer")
        self.frame.set_child(self.picture)
        stage.append(self.frame)
        main.append(stage)
        drag = Gtk.GestureDrag.new()
        drag.connect("drag-begin", lambda _, x, y: setattr(self, "down", (x, y)))
        drag.connect("drag-end", self.release)
        self.picture.add_controller(drag)
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self.scroll)
        self.picture.add_controller(scroll)
        tray = box()
        tray.add_css_class("tray")
        self.caption = label("", "note")
        self.caption.set_hexpand(True)
        tray.append(self.caption)
        self.typing = Gtk.Entry(placeholder_text="Send test text", width_chars=15)
        self.typing.connect("activate", lambda _: self.send_text())
        tray.append(self.typing)
        tray.append(button("Send", self.send_text))
        main.append(tray)
        self.win.present()
        self.sync()
        GLib.timeout_add(600, self.refresh)
        self.start()

    def sync(self):
        device = self.mode == "android"
        for btn, active in [(self.android_btn, device), (self.web_btn, not device)]:
            if active:
                btn.add_css_class("on")
            else:
                btn.remove_css_class("on")
        self.apk.set_visible(device)
        self.stop.set_visible(device)
        self.recent.set_sensitive(device)
        self.go_btn.set_label("Open app" if device else "Visit")
        self.entry.set_placeholder_text("Android package" if device else "Website address")
        self.tip.set_text(
            "Drag to swipe. Leaving Android stops only a phone started here."
            if device
            else "Tap or scroll the screen. This Chromium session is temporary."
        )
        self.take.set_sensitive(self.data is not None)

    def task(self, fn, status=None):
        if self.closed or self.busy:
            return
        # A refresh runs on the same serial executor but never blocks a click.
        if not status:
            if self.refreshing:
                return
            self.refreshing = True
        if status:
            self.busy = True
            self.status.set_text(status)
        self.pool.submit(fn).add_done_callback(lambda f: GLib.idle_add(self.finished, f, bool(status)))

    def finished(self, future, report):
        if report:
            self.busy = False
        else:
            self.refreshing = False
            if self.busy:
                return False
        if self.closed:
            return False
        try:
            result = future.result()
            if result is None:
                self.clear()
                self.status.set_text("Device stopped")
                return False
            data, meta = result
            if "rgba" in meta:
                width, height = meta["rgba"]
                texture = Gdk.MemoryTexture.new(
                    width, height, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(data), 4 * width
                )
            else:
                texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
            self.data = texture
            self.pixels = w, h = (texture.get_width(), texture.get_height())
            self.frame.set_ratio(w / h)
            self.picture.set_paintable(texture)
            self.connected = True
            self.caption.set_text(
                f"{self.profile.title()}   /   {w} × {h}   "
                + ("Android 16" if self.mode == "android" else "Chromium")
            )
            if report:
                self.status.set_text("Horizontal overflow" if meta.get("layout", 0) > w + 1 else "Connected")
            self.take.set_sensitive(True)
        except (PhoneError, GLib.Error, OSError, ValueError, subprocess.SubprocessError) as exc:
            if not report or self.data is None:
                self.clear()
            self.status.set_text(str(exc)[:150])
        return False

    def clear(self):
        self.connected = False
        self.pixels = self.data = None
        self.take.set_sensitive(False)
        self.caption.set_text("")
        self.picture.set_paintable(None)

    def start(self):
        self.clear()
        if self.mode == "android":

            def boot():
                if self.closed:
                    return
                if self.attached and android.state()["state"] == "stopped":
                    self.release_phone()
                if not self.attached:
                    self.phone.enter_context(
                        android.test_device(self.profile, use_running=True, cancelled=lambda: self.closed)
                    )
                    self.attached = True
                if self.android_landscape:
                    android.rotate(True)
                    self.android_landscape = False
                return android.preview()

            self.task(boot, "Starting Android…")
        else:
            url = self.entry.get_text().strip() or "demo"

            def web():
                self.release_phone()
                if not self.browser:
                    self.browser = Browser()
                return self.browser.request("new", url=url, profile=self.profile, landscape=self.landscape)

            self.task(web, "Loading preview…")

    def switch(self, mode):
        if self.busy:
            return
        if self.mode != mode:
            self.mode = mode
            self.entry.set_text("com.android.settings" if mode == "android" else "demo")
        self.sync()
        self.start()

    def choose(self, picker, *_):
        updated = self.profiles[picker.get_selected()]
        if updated == self.profile:
            return
        if self.busy or (self.mode == "android" and self.attached):
            picker.set_selected(self.profiles.index(self.profile))
            self.status.set_text(
                "Stop Android before switching." if self.mode == "android" else "Wait for the preview."
            )
            return
        self.profile = updated
        self.start()

    def refresh(self):
        if self.closed:
            return False
        if self.connected and not self.busy and not self.refreshing:
            now = time.monotonic()
            if not performance.refresh_due(self.win.is_active(), self.win.get_mapped(), self.last_poll, now):
                return True
            self.last_poll = now
            if self.mode == "android":
                self.task(android.preview)
            else:
                self.task(lambda: self.browser.request("frame"))
        return True

    def action(self, command, **kwargs):
        if not self.connected or self.busy:
            return

        def work():
            if self.mode == "web":
                return self.browser.request(command, **kwargs)
            if command == "tap":
                android.input_event("tap", [kwargs["x"], kwargs["y"]])
            elif command == "swipe":
                android.input_event("swipe", kwargs["coords"])
            elif command == "key":
                android.input_event("key", [kwargs["key"]])
            elif command == "rotate":
                android.rotate(self.pixels[0] < self.pixels[1])
            elif command == "text":
                android.enter_text(kwargs["text"])
            elif command == "go":
                android.open_app(kwargs["url"])
            elif command == "apk":
                android.install(kwargs["path"])
            time.sleep(0.15)
            return android.preview()

        self.task(work, "Working…")

    def go(self):
        if not self.connected:
            if not self.busy:
                self.start()
            return
        self.action("go", url=self.entry.get_text().strip() or "demo")

    def go_home(self):
        if self.mode == "web":
            self.entry.set_text("demo")
            self.go()
        else:
            self.key("home")

    def key(self, key):
        if self.mode == "web":
            self.action("back")
        else:
            self.action("key", key=key)

    def rotate(self):
        if self.connected and not self.busy:
            if self.mode == "web":
                self.landscape = not self.landscape
            self.action("rotate")

    def send_text(self):
        text = self.typing.get_text()
        if text and self.connected and not self.busy:
            self.typing.set_text("")
            self.action("text", text=text)

    def release(self, gesture, dx, dy):
        if not self.pixels:
            return
        x, y = self.down

        def point(a, b):
            return coordinates(a, b, self.picture.get_width(), self.picture.get_height(), self.pixels)

        first, last = point(x, y), point(x + dx, y + dy)
        if not first or not last:
            return
        if math.hypot(dx, dy) < 6:
            self.action("tap", x=first[0], y=first[1])
        elif self.mode == "android":
            self.action("swipe", coords=[*first, *last])
        else:
            self.action("scroll", x=first[0], y=first[1], dy=first[1] - last[1])

    def scroll(self, _, dx, dy):
        if self.pixels and dy:
            w, h = self.pixels
            if self.mode == "web":
                self.action("scroll", x=w // 2, y=h // 2, dy=180 if dy > 0 else -180)
            else:
                a, b = h * 3 // 4, h // 4
                if dy < 0:
                    a, b = b, a
                self.action("swipe", coords=[w // 2, a, w // 2, b])
        return True

    def save(self):
        if self.data:
            try:
                info = screenshot(self.data.save_to_png_bytes().get_data())
                self.status.set_text("Saved " + Path(info["path"]).name)
            except OSError as exc:
                self.status.set_text(str(exc))

    def captures(self):
        RESULTS.mkdir(mode=0o700, parents=True, exist_ok=True)
        Gio.AppInfo.launch_default_for_uri(RESULTS.as_uri(), None)

    def select_apk(self):
        picker = Gtk.FileDialog(title="Install a trusted APK on Richy Phone")

        def selected(dialog, result):
            try:
                path = dialog.open_finish(result).get_path()
                if path:
                    self.action("apk", path=path)
            except GLib.Error:
                pass

        picker.open(self.win, None, selected)

    def release_phone(self):
        self.attached = False
        self.phone.close()

    def shutdown(self):
        def stop():
            android.stop()
            self.release_phone()

        self.task(stop, "Stopping Android…")

    def close(self, *_):
        self.closed = True
        self.pool.submit(self.release_phone)
        self.pool.submit(lambda: self.browser.close() if self.browser else None)
        self.pool.shutdown(wait=False)
        return False


def launch(args):
    GLib.set_prgname("org.richy.Phone")
    if args.android:
        args.url = "com.android.settings"
    else:
        web_url(args.url)
    app = Gtk.Application(application_id="org.richy.Phone", flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(app):
        app.studio = Studio(app, args)

    app.connect("activate", activate)
    return app.run([])
