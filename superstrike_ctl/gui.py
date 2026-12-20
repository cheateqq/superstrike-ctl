import shutil
import subprocess

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from . import config  # noqa: E402
from .hidpp import (HAPTIC_LABELS, RATE_LABELS, DeviceNotFound, HidppError,  # noqa: E402
                    Superstrike, snap)

APP_ID = "io.github.superstrike_ctl"
SERVICE = "superstrike-ctl.service"


class Debouncer:
    def __init__(self, ms=250):
        self.ms, self.ids = ms, {}

    def __call__(self, key, fn):
        if key in self.ids:
            GLib.source_remove(self.ids[key])

        def fire():
            self.ids.pop(key, None)
            fn()
            return False
        self.ids[key] = GLib.timeout_add(self.ms, fire)


def level_row(title, subtitle, lo, hi, left_mark, right_mark):
    row = Adw.ActionRow(title=title, subtitle=subtitle)
    scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, 1)
    scale.set_digits(0)
    scale.set_draw_value(True)
    scale.set_value_pos(Gtk.PositionType.LEFT)
    scale.set_hexpand(True)
    scale.set_size_request(260, -1)
    scale.set_valign(Gtk.Align.CENTER)
    for v in range(lo, hi + 1):
        label = left_mark if v == lo else right_mark if v == hi else None
        scale.add_mark(v, Gtk.PositionType.BOTTOM, label)
    row.add_suffix(scale)
    return row, scale


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="SUPERSTRIKE Control")
        self.set_default_size(620, 820)
        self.dev = None
        self.cfg = config.load()
        self.loading = False
        self.debounce = Debouncer()

        self.toasts = Adw.ToastOverlay()
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Reconnect / refresh")
        refresh.connect("clicked", lambda *_: self.connect_device())
        header.pack_start(refresh)
        view.add_top_bar(header)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.status = Adw.StatusPage(icon_name="input-mouse-symbolic", title="Looking for mouse…")
        retry = Gtk.Button(label="Retry", halign=Gtk.Align.CENTER)
        retry.add_css_class("pill")
        retry.add_css_class("suggested-action")
        retry.connect("clicked", lambda *_: self.connect_device())
        self.status.set_child(retry)
        self.stack.add_named(self.status, "status")
        self.stack.add_named(self.build_page(), "main")

        self.toasts.set_child(self.stack)
        view.set_content(self.toasts)
        self.set_content(view)

        GLib.idle_add(self.connect_device)
        GLib.timeout_add_seconds(60, self.refresh_battery)

    # ---------------- UI ----------------
    def build_page(self):
        page = Adw.PreferencesPage()

        # Device
        g = Adw.PreferencesGroup()
        self.dev_row = Adw.ActionRow(title="PRO X2 SUPERSTRIKE", subtitle="")
        self.dev_row.add_prefix(Gtk.Image(icon_name="input-mouse-symbolic", pixel_size=32))
        self.batt_label = Gtk.Label(css_classes=["title-3"])
        self.batt_bar = Gtk.LevelBar(min_value=0, max_value=100, valign=Gtk.Align.CENTER)
        self.batt_bar.set_size_request(80, -1)
        box = Gtk.Box(spacing=10, valign=Gtk.Align.CENTER)
        box.append(self.batt_bar)
        box.append(self.batt_label)
        self.dev_row.add_suffix(box)
        g.add(self.dev_row)
        page.add(g)

        # HITS
        self.hits_widgets = {}
        self.link = Adw.SwitchRow(title="Same settings for both buttons", active=True)
        self.link.connect("notify::active", self.on_link)
        lg = Adw.PreferencesGroup(title="Analog Switches (HITS)",
                                  description="Inductive click tuning, stored on the mouse.")
        lg.add(self.link)
        page.add(lg)
        for b, name in ((0, "Left Click"), (1, "Right Click")):
            grp = Adw.PreferencesGroup(title=name)
            act_row, act = level_row("Actuation point", "How far the button travels before it clicks",
                                     1, 10, "Shallow", "Deep")
            rt_row, rt = level_row("Rapid trigger", "How quickly the click resets after it lifts",
                                   1, 5, "Low", "High")
            hap = Adw.ComboRow(title="Click haptics", subtitle="Strength of the simulated click",
                               model=Gtk.StringList.new(HAPTIC_LABELS))
            for w in (act_row, rt_row, hap):
                grp.add(w)
            act.connect("value-changed", self.on_hits, b)
            rt.connect("value-changed", self.on_hits, b)
            hap.connect("notify::selected", self.on_hits, b)
            self.hits_widgets[b] = (act, rt, hap, grp)
            page.add(grp)

        # Sensor
        sg = Adw.PreferencesGroup(title="Sensor &amp; Polling")
        self.sw = Adw.SwitchRow(title="Software control",
                                subtitle="Override the onboard profile so DPI and polling rate can "
                                         "be set here. Turn off to use the onboard profile again.")
        self.sw.connect("notify::active", self.on_software)
        sg.add(self.sw)
        self.dpi = Adw.SpinRow(title="DPI", digits=0,
                               adjustment=Gtk.Adjustment(lower=100, upper=44000, step_increment=50,
                                                         page_increment=400, value=800))
        self.dpi.connect("notify::value", self.on_dpi)
        sg.add(self.dpi)
        presets = Adw.ActionRow(title="Quick presets")
        pbox = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        for v in (400, 800, 1600, 3200):
            btn = Gtk.Button(label=str(v), css_classes=["flat"])
            btn.connect("clicked", lambda _b, v=v: self.dpi.set_value(v))
            pbox.append(btn)
        presets.add_suffix(pbox)
        sg.add(presets)
        self.rate = Adw.ComboRow(title="Polling rate")
        self.rate.connect("notify::selected", self.on_rate)
        sg.add(self.rate)
        self.sensor_rows = (self.dpi, presets, self.rate)
        page.add(sg)

        # Background
        bg = Adw.PreferencesGroup(title="Background")
        self.svc = Adw.SwitchRow(title="Keep settings applied",
                                 subtitle="Runs a small user service that re-applies your settings "
                                          "when the mouse wakes, reconnects or is power-cycled.")
        self.svc.set_active(self.service_enabled())
        self.svc.connect("notify::active", self.on_service)
        self.svc.set_sensitive(shutil.which("systemctl") is not None)
        bg.add(self.svc)
        page.add(bg)
        return page

    def toast(self, msg):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(str(msg)), timeout=4))

    # ---------------- device ----------------
    def connect_device(self):
        if self.dev:
            self.dev.close()
            self.dev = None
        try:
            self.dev = Superstrike.find()
            self.load_from_device()
            self.stack.set_visible_child_name("main")
        except (DeviceNotFound, HidppError, TimeoutError, OSError) as e:
            self.status.set_title("Mouse not found")
            self.status.set_description(str(e))
            self.stack.set_visible_child_name("status")
        return False

    def guard(self, fn, *args):
        if not self.dev:
            return None
        try:
            return fn(*args)
        except (HidppError, TimeoutError, OSError) as e:
            self.toast(f"Mouse: {e}")
        return None

    def load_from_device(self):
        d = self.dev
        self.loading = True
        try:
            self.dev_row.set_title(d.name())
            self.dev_row.set_subtitle(f"Firmware {d.firmware()}")
            self.refresh_battery()
            caps = d.hits_caps()
            vals = [d.hits(b) for b in (0, 1)]
            for b, (act, rt, hap, _) in self.hits_widgets.items():
                act.set_range(1, caps["actuation_max"])
                rt.set_range(1, caps["rapid_max"])
                act.set_value(vals[b]["actuation"])
                rt.set_value(vals[b]["rapid"])
                hap.set_selected(vals[b]["haptics"])
            same = all(vals[0][k] == vals[1][k] for k in ("actuation", "rapid", "haptics"))
            self.link.set_active(same)
            self.hits_widgets[1][3].set_visible(not same)
            self.hits_widgets[0][3].set_title("Both Buttons" if same else "Left Click")

            self.dpi_values = d.dpi_ranges()
            if self.dpi_values:
                adj = self.dpi.get_adjustment()
                adj.set_lower(self.dpi_values[0])
                adj.set_upper(self.dpi_values[-1])
            self.rates = d.supported_rates()
            self.rate.set_model(Gtk.StringList.new([f"{RATE_LABELS[i]} Hz" for i in self.rates]))
            host = d.host_mode()
            self.sw.set_active(host)
            for r in self.sensor_rows:
                r.set_sensitive(host)
            self.dpi.set_value(d.dpi()[0])
            cur = d.rate()
            if cur in self.rates:
                self.rate.set_selected(self.rates.index(cur))
        finally:
            self.loading = False

    def refresh_battery(self):
        r = self.guard(self.dev.battery) if self.dev else None
        if r:
            pct, st = r
            self.batt_bar.set_value(pct)
            self.batt_label.set_label(f"{pct}%")
            self.batt_label.set_tooltip_text(st)
            self.batt_bar.set_tooltip_text(st)
        return True

    # ---------------- handlers ----------------
    def save_cfg(self):
        config.save(self.cfg)

    def on_link(self, *_):
        linked = self.link.get_active()
        self.hits_widgets[1][3].set_visible(not linked)
        self.hits_widgets[0][3].set_title("Both Buttons" if linked else "Left Click")
        if linked and not self.loading:
            self.on_hits(None, None, 0)

    def on_hits(self, _w, _p, b=None):
        if b is None:  # Gtk.Scale value-changed passes (widget, b)
            b = _p
        if self.loading:
            return
        self.debounce(f"hits{b}", lambda: self.write_hits(b))

    def write_hits(self, b):
        act, rt, hap, _ = self.hits_widgets[b]
        vals = {"actuation": int(act.get_value()), "rapid": int(rt.get_value()),
                "haptics": int(hap.get_selected())}
        targets = (0, 1) if self.link.get_active() and b == 0 else (b,)
        for t in targets:
            if self.guard(self.dev.set_hits, t, vals["actuation"], vals["rapid"], vals["haptics"]) is None \
                    and not self.dev:
                return
            self.cfg["hits"][str(t)] = dict(vals)
        if len(targets) == 2:  # mirror into the hidden right-button widgets
            self.loading = True
            r_act, r_rt, r_hap, _ = self.hits_widgets[1]
            r_act.set_value(vals["actuation"])
            r_rt.set_value(vals["rapid"])
            r_hap.set_selected(vals["haptics"])
            self.loading = False
        self.save_cfg()

    def on_software(self, *_):
        on = self.sw.get_active()
        for r in self.sensor_rows:
            r.set_sensitive(on)
        if self.loading:
            return
        self.guard(self.dev.set_host_mode, on)
        self.cfg["software_control"] = on
        if on:  # push current UI values
            self.write_dpi()
            self.write_rate()
        else:
            self.toast("Onboard profile restored")
            GLib.timeout_add(300, lambda: (self.load_from_device(), False)[1])
        self.save_cfg()

    def on_dpi(self, *_):
        if not self.loading:
            self.debounce("dpi", self.write_dpi)

    def write_dpi(self):
        v = snap(int(self.dpi.get_value()), getattr(self, "dpi_values", []))
        if v != int(self.dpi.get_value()):
            self.loading = True
            self.dpi.set_value(v)
            self.loading = False
        self.guard(self.dev.set_dpi, v)
        self.cfg["dpi"] = v
        self.save_cfg()

    def on_rate(self, *_):
        if not self.loading:
            self.write_rate()

    def write_rate(self):
        i = self.rate.get_selected()
        if not getattr(self, "rates", None) or i >= len(self.rates):
            return
        self.guard(self.dev.set_rate, self.rates[i])
        self.cfg["rate"] = self.rates[i]
        self.save_cfg()

    # ---------------- service ----------------
    def service_enabled(self):
        try:
            return subprocess.run(["systemctl", "--user", "is-enabled", SERVICE],
                                  capture_output=True, text=True).stdout.strip() == "enabled"
        except OSError:
            return False

    def on_service(self, *_):
        verb = "enable" if self.svc.get_active() else "disable"
        r = subprocess.run(["systemctl", "--user", verb, "--now", SERVICE],
                           capture_output=True, text=True)
        if r.returncode:
            self.toast(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else f"Could not {verb} service")


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)

    def do_activate(self):
        win = self.get_active_window() or Window(self)
        win.present()


def run():
    return App().run([])
