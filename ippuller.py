#!/usr/bin/env python3
"""
anydesk_watch.py - live TUI monitor for AnyDesk endpoints.

  PEER  green  = real direct connection
  RELAY yellow = AnyDesk relay server, peer IP hidden
  LAN   grey   = private address on your own network

pip install textual psutil requests
Run as Administrator / root. Best in Windows Terminal or a modern terminal.

Keys: f filter peers-only | c clear | s save CSV | q quit
"""

import csv
import ipaddress
import time
from datetime import datetime

import psutil
import requests
from rich.text import Text

from textual import work
from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Static

GEO_URL = ("http://ip-api.com/json/{ip}"
           "?fields=status,country,regionName,city,isp,org,as,query")

STYLE = {
    "peer":    ("bold green", "PEER"),
    "relay":   ("yellow", "RELAY"),
    "lan":     ("grey50", "LAN"),
    "unknown": ("bold red", "?????"),
}
LIVE_WINDOW = 5.0

_geo_cache = {}

BANNER = """\
▄▀█ █▄░█ █▄█ █▀▄ █▀▀ █▀ █▄▀
█▀█ █░▀█ ░█░ █▄▀ ██▄ ▄█ █░█

█ █▀▀  █▀▀ █░█ █▄▄ █▄▄ █▀▀ █▀█
█ █▀▀  █▀▀ █▄█ █▄▄ █▄▄ ██▄ █▀▄"""


def is_private(ip):
    try:
        return ipaddress.ip_address(ip).is_private
    except ValueError:
        return False


def geo(ip):
    if ip in _geo_cache:
        return _geo_cache[ip]
    try:
        d = requests.get(GEO_URL.format(ip=ip), timeout=5).json()
    except Exception as exc:
        d = {"status": "fail", "error": str(exc)}
    _geo_cache[ip] = d
    return d


def classify(ip):
    """Return (kind, location, isp)."""
    if is_private(ip):
        return "lan", "local network", "-"

    d = geo(ip)
    if d.get("status") != "success":
        return "unknown", d.get("error", "lookup failed"), "-"

    blob = f"{d.get('org','')} {d.get('as','')} {d.get('isp','')}".lower()
    loc = ", ".join(x for x in (d.get("city"), d.get("regionName"),
                                d.get("country")) if x) or "?"
    isp = d.get("isp") or d.get("org") or "?"

    if "anydesk" in blob:
        return "relay", loc, isp
    return "peer", loc, isp


def anydesk_pids():
    pids = set()
    for p in psutil.process_iter(["pid", "name"]):
        if "anydesk" in (p.info["name"] or "").lower():
            pids.add(p.info["pid"])
    return pids


class SplashScreen(Screen):
    CSS = """
    SplashScreen { align: center middle; background: #0e1116; }
    #splashbox { width: auto; height: auto; padding: 1 3;
                 border: round #24405e; background: #10161f; }
    #banner { color: #4ea1ff; text-style: bold; }
    #tagline { color: #7f8ea3; }
    #byline { color: #d8b25a; text-style: bold; }
    #boot { color: #4c6b52; height: 5; }
    #hint { color: #4a5666; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="splashbox"):
            yield Static(BANNER, id="banner")
            yield Static("live peer discovery  ·  geo lookup  ·  csv export",
                         id="tagline")
            yield Static("made by NotPonoskas", id="byline")
            yield Static("", id="boot")
            yield Static("press any key to skip", id="hint")

    def on_mount(self):
        self._closed = False
        self._lines = []
        steps = [
            "  [>] loading socket inspector",
            "  [>] probing AnyDesk processes",
            "  [>] warming geo cache",
            "  [ok] ready",
        ]
        for i, line in enumerate(steps):
            self.set_timer(0.35 + i * 0.45, lambda l=line: self._add(l))
        self.set_timer(3.0, self.close)

    def _add(self, line):
        self._lines.append(line)
        self.query_one("#boot", Static).update("\n".join(self._lines))

    def close(self):
        if not self._closed:
            self._closed = True
            self.app.pop_screen()

    def on_key(self, event):
        self.close()


class AnyDeskWatch(App):
    TITLE = "Anydesk IP Puller"
    SUB_TITLE = "by NotPonoskas"

    CSS = """
    Screen { background: #0e1116; }
    #status { height: 1; padding: 0 1; background: #151b24; color: #9fb0c6; }
    #detail { height: 7; padding: 1 1; background: #151b24;
              border-top: solid #2a3444; color: #c8d4e3; }
    DataTable { height: 1fr; background: #0e1116; }
    DataTable > .datatable--header { background: #1b232e; color: #8fa3bb;
                                     text-style: bold; }
    DataTable > .datatable--cursor { background: #24405e; }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("f", "toggle_filter", "Peers only"),
        ("c", "clear", "Clear"),
        ("s", "save", "Save CSV"),
    ]

    def __init__(self):
        super().__init__()
        self.records = {}
        self.peers_only = False
        self.denied = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static("starting...", id="status")
        yield DataTable(id="table", cursor_type="row", zebra_stripes=True)
        yield Static("Select a row for details.", id="detail")
        yield Footer()

    def on_mount(self):
        self.push_screen(SplashScreen())
        t = self.query_one(DataTable)
        t.add_column("TYPE", key="type", width=6)
        t.add_column("REMOTE IP", key="ip", width=18)
        t.add_column("PORT", key="port", width=6)
        t.add_column("LOCATION", key="loc", width=28)
        t.add_column("ISP / ASN", key="isp")
        t.add_column("HITS", key="hits", width=5)
        t.add_column("LAST SEEN", key="age", width=10)
        self.set_interval(1.5, self.scan)

    # ---------- data collection (off the UI thread) ----------

    @work(thread=True, exclusive=True)
    def scan(self):
        pids = anydesk_pids()
        rows = []
        if pids:
            try:
                conns = psutil.net_connections(kind="inet")
            except psutil.AccessDenied:
                self.denied = True
                conns = []
            for c in conns:
                if c.pid not in pids or not c.raddr:
                    continue
                ip, port = c.raddr.ip, c.raddr.port
                if ip.startswith("0.0.0.0"):
                    continue
                kind, loc, isp = classify(ip)
                rows.append((ip, port, kind, loc, isp))
        self.call_from_thread(self.apply, rows, bool(pids))

    # ---------- rendering (UI thread) ----------

    def apply(self, rows, running):
        table = self.query_one(DataTable)
        now = time.time()

        for ip, port, kind, loc, isp in rows:
            key = f"{ip}:{port}"
            rec = self.records.get(key)
            if rec is None:
                rec = {"ip": ip, "port": port, "kind": kind, "loc": loc,
                       "isp": isp, "hits": 0, "last": now, "first": now}
                self.records[key] = rec
                if not (self.peers_only and kind != "peer"):
                    table.add_row(
                        Text(STYLE[kind][1], style=STYLE[kind][0]),
                        ip, str(port), loc, isp, "0", "now", key=key)
            else:
                rec["hits"] += 1
                rec["last"] = now
                if key in table.rows:
                    table.update_cell(key, "hits", str(rec["hits"]))

        for key, rec in self.records.items():
            if key not in table.rows:
                continue
            age = now - rec["last"]
            table.update_cell(key, "age", "live" if age < LIVE_WINDOW
                              else f"{int(age)}s ago")

        live = sum(1 for r in self.records.values()
                   if now - r["last"] < LIVE_WINDOW)
        peers = sum(1 for r in self.records.values()
                    if r["kind"] == "peer" and now - r["last"] < LIVE_WINDOW)
        state = "running" if running else "not running"
        if self.denied:
            state += " | NOT ELEVATED - rerun as admin/root"
        flag = "   [b]PEERS ONLY[/b]" if self.peers_only else ""
        self.query_one("#status", Static).update(
            f"AnyDesk: {state}   peers live: {peers}   "
            f"total live: {live}   tracked: {len(self.records)}{flag}")

    def on_data_table_row_highlighted(self, event):
        rec = self.records.get(event.row_key.value)
        detail = self.query_one("#detail", Static)
        if not rec:
            detail.update("Select a row for details.")
            return
        first = datetime.fromtimestamp(rec["first"]).strftime("%H:%M:%S")
        detail.update(
            f"[{STYLE[rec['kind']][0]}]{STYLE[rec['kind']][1]}[/]  "
            f"{rec['ip']}:{rec['port']}\n"
            f"Location : {rec['loc']}\n"
            f"ISP / ASN: {rec['isp']}\n"
            f"First seen {first} | observations {rec['hits']}"
        )

    # ---------- actions ----------

    def action_toggle_filter(self):
        self.peers_only = not self.peers_only
        table = self.query_one(DataTable)
        table.clear()
        for key, rec in self.records.items():
            if self.peers_only and rec["kind"] != "peer":
                continue
            table.add_row(Text(STYLE[rec["kind"]][1], style=STYLE[rec["kind"]][0]),
                          rec["ip"], str(rec["port"]), rec["loc"], rec["isp"],
                          str(rec["hits"]), "live", key=key)

    def action_clear(self):
        self.records.clear()
        self.query_one(DataTable).clear()
        self.query_one("#detail", Static).update("Select a row for details.")

    def action_save(self):
        if not self.records:
            self.notify("Nothing to save.", severity="warning")
            return
        path = f"anydesk_log_{datetime.now():%Y%m%d_%H%M%S}.csv"
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["ip", "port", "type", "location", "isp", "hits",
                        "first_seen", "last_seen"])
            for r in self.records.values():
                w.writerow([r["ip"], r["port"], r["kind"], r["loc"], r["isp"],
                            r["hits"],
                            datetime.fromtimestamp(r["first"]).isoformat(),
                            datetime.fromtimestamp(r["last"]).isoformat()])
        self.notify(f"Saved {path}")


if __name__ == "__main__":
    AnyDeskWatch().run()