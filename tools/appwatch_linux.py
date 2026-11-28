"""deskbuddy-appwatch for Linux: reports Chat activity in the Claude desktop app to the Desk Buddy bridge.

The Linux counterpart of tools/appwatch/main.swift, and it sends the bridge the same JSON
(http://127.0.0.1:47823/app), so all the rules for what counts as "working" or "needs you" stay in
the bridge's AppPages. Every 2 s it reads the Claude app's accessibility tree over AT-SPI (D-Bus,
through the pure-Python jeepney library) and reports, per conversation page on screen:
  buttons  - button labels inside the page (e.g. "Stop response", "Allow once")
  statuses - text of the page's live status regions (e.g. "Claude is responding")
  markers  - short static texts that look like status words (e.g. "Asking a question")
and app-wide:
  sidebar  - each sidebar row with a status badge: {row, status} (e.g. "Work priorities", "Running")
  tabs     - the mode switch labels ("Claude", "Code")
  labels   - short control labels that look like status or usage info, e.g.
             "Usage: Weekly · all models: 8%, Resets Fri 5:00 AM"
  notices  - the app's desktop notifications of the last hour: {title, body, t}, e.g.
             "Causes of war", "Claude needs your input to continue"
The notices are there because Chromium stops updating a hidden window's tree (on another i3
workspace, say), while the app still sends its "needs your input" notification. They're read off
the session bus (org.freedesktop.Notifications.Notify calls, watched with BecomeMonitor).
No message text is sent: static text is only included when it is short and matches status words, and
the app-wide labels skip everything inside a message (an "article" in the tree).

The app (Chromium) only fills in its web content for assistive tools when it was started with
--force-renderer-accessibility (tools/install_bridge_linux.sh adds that to its launcher). Until
then the tree stops at the window frames, and this reports "trusted": false, like the Mac helper
without its Accessibility permission.

Run by tools/install_bridge_linux.sh as the systemd user service deskbuddy-appwatch.service.
By hand:  ~/.desk-buddy/venv/bin/python tools/appwatch_linux.py [--once]   (--once prints one report)
"""
import json, os, re, sys, threading, time, urllib.request

ENDPOINT = "http://127.0.0.1:47823/app"
APP_NAME = "claude-desktop"                  # the app's name on the accessibility bus
EVERY = 2.0
RESEND = 30                                  # resend an unchanged report this often (the bridge expires silence)
MAX_NODES = 6000                             # a long transcript is a big tree; the page is virtualised anyway
MAX_DEPTH = 60
NOTICE_APP = "Claude"                        # the app_name the app gives its notifications
NOTICE_KEEP = 3600

MARKER_WORDS = re.compile(r"\b(asking|question|awaiting|waiting|approv|allow|permission|working|running|thinking|responding|needs|input)", re.I)
LABEL_WORDS = re.compile(r"usage|limit|resets|% used|awaiting|needs (you|your)|approval|permission|working|running|responding|thinking|asking", re.I)
BUTTONS = {"button", "push button", "menu button", "combo box"}
TEXTS = {"static", "label", "text"}
STATUS = {"statusbar", "status bar"}


def clip(s, n=80):
    return s[:n]


def account_of_args(args):
    """"work" for a copy started with --user-data-dir=…/Claude-Work, "personal" for the default folder."""
    for a in args:
        if a.startswith("--user-data-dir="):
            name = os.path.basename(a[len("--user-data-dir="):].rstrip("/"))
            return name[len("Claude-"):].lower() if name.startswith("Claude-") else name.lower()
    return "personal"


# ---- scanning: plain Python over a fetched tree {"role", "name", "kids"} ----

def text_of(node):
    """A status region's text: its own name, else the names of the text right inside it."""
    s = node["name"].strip()
    if not s:
        s = " ".join(k["name"].strip() for k in node["kids"] if k["role"] in TEXTS and k["name"].strip())
    return clip(s)


def scan(frames):
    """One copy of the app (its window frames, as fetched trees) -> the snapshot the bridge reads."""
    snap = {"pages": {}, "sidebar": [], "tabs": [], "labels": []}

    def walk(e, depth, page, row, in_msg):
        if depth > MAX_DEPTH:
            return
        role, name = e["role"], e["name"].strip()
        in_msg = in_msg or role == "article"            # a message in the transcript
        if role == "document web":
            # Code pages: hooks cover the content, so only their tabs and labels count. An untitled
            # document is an empty helper view, not a conversation.
            page = None if (not name or name.endswith("Claude Code")) else name
            if page is not None:
                snap["pages"].setdefault(page, {"buttons": [], "statuses": [], "markers": []})
        elif role == "radio button" and name and clip(name) not in snap["tabs"]:
            snap["tabs"].append(clip(name))
        # plain text only when it reads like the usage label: on Code pages the transcript isn't in an
        # "article", so its sentences would otherwise match words like "usage" or "running"
        if (role in BUTTONS or (role in TEXTS and not in_msg and name.lower().startswith("usage"))) \
                and name and len(name) <= 100 and len(snap["labels"]) < 40 \
                and name not in snap["labels"] and LABEL_WORDS.search(name):
            snap["labels"].append(name)
        if page is not None:
            pg = snap["pages"][page]
            if role in BUTTONS and name:
                pg["buttons"].append(clip(name))
            elif role in STATUS:
                s = text_of(e)
                if s:
                    pg["statuses"].append(s)
                    # a sidebar row is a button whose label is "<title> <status>", with the badge inside it
                    if row and row.endswith(s) and len(row) > len(s):
                        snap["sidebar"].append({"row": clip(row[:-len(s)].strip()), "status": s})
            elif role in TEXTS and name and len(name) <= 40 and MARKER_WORDS.search(name):
                pg["markers"].append(name)
        if role in BUTTONS and name:
            row = name
        for k in e["kids"]:
            walk(k, depth + 1, page, row, in_msg)

    for f in frames:
        walk(f, 0, None, None, False)
    return snap


def exposed(frames):
    """Does the app show its web content? Without --force-renderer-accessibility there's none."""
    def any_doc(e, depth=0):
        return e["role"] == "document web" or (depth < 30 and any(any_doc(k, depth + 1) for k in e["kids"]))
    return any(any_doc(f) for f in frames)


# ---- AT-SPI over D-Bus ----

class Atspi:
    def __init__(self):
        from jeepney import DBusAddress, new_method_call
        from jeepney.io.blocking import open_dbus_connection
        self.DBusAddress, self.call = DBusAddress, new_method_call
        session = open_dbus_connection(bus="SESSION")
        try:
            reply = session.send_and_get_reply(new_method_call(
                DBusAddress("/org/a11y/bus", bus_name="org.a11y.Bus", interface="org.a11y.Bus"), "GetAddress"), timeout=3)
        finally:
            session.close()
        self.bus = open_dbus_connection(bus=reply.body[0])
        self.nodes = 0

    def close(self):
        self.bus.close()

    def _ask(self, name, path, iface, method, sig=None, args=()):
        addr = self.DBusAddress(path, bus_name=name, interface=iface)
        msg = self.call(addr, method, sig, args) if sig else self.call(addr, method)
        reply = self.bus.send_and_get_reply(msg, timeout=2)
        if reply.header.message_type.name == "error":
            raise RuntimeError(f"{method}: {reply.body}")
        return reply.body

    def children(self, ref):
        return [tuple(c) for c in self._ask(*ref, "org.a11y.atspi.Accessible", "GetChildren")[0]]

    def name(self, ref):
        return self._ask(*ref, "org.freedesktop.DBus.Properties", "Get", "ss", ("org.a11y.atspi.Accessible", "Name"))[0][1]

    def role(self, ref):
        return self._ask(*ref, "org.a11y.atspi.Accessible", "GetRoleName")[0]

    def pid(self, bus_name):
        return self._ask("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                         "GetConnectionUnixProcessID", "s", (bus_name,))[0]

    def apps(self):
        """Bus names of the running copies of the Claude app."""
        out = []
        for ref in self.children(("org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root")):
            try:
                if self.name(ref) == APP_NAME:
                    out.append(ref)
            except Exception:
                pass                                   # an app that went away mid-scan
        return out

    def fetch(self, ref, depth=0):
        """The tree under ref as {"role", "name", "kids"} (null children are placeholders: skipped)."""
        self.nodes += 1
        node = {"role": self.role(ref), "name": self.name(ref) or "", "kids": []}
        if depth < MAX_DEPTH:
            for c in self.children(ref):
                if c[1].endswith("/null") or self.nodes >= MAX_NODES:
                    continue
                try:
                    node["kids"].append(self.fetch(c, depth + 1))
                except Exception:
                    pass                               # a node that disappeared while we read it
        return node


class Notices:
    """The Claude app's desktop notifications, per account, watched on the session bus."""

    def __init__(self):
        self.lock, self.by_account = threading.Lock(), {}
        threading.Thread(target=self._run, daemon=True).start()

    def recent(self, acct):
        with self.lock:
            keep = [x for x in self.by_account.get(acct, []) if time.time() - x["t"] < NOTICE_KEEP]
            self.by_account[acct] = keep
            return list(keep)

    def _run(self):
        while True:
            try:
                self._watch()
            except Exception as e:
                print(f"can't watch notifications: {e}", file=sys.stderr, flush=True)
            time.sleep(10)

    def _watch(self):
        from jeepney import DBusAddress, HeaderFields, new_method_call
        from jeepney.io.blocking import open_dbus_connection
        bus = DBusAddress("/org/freedesktop/DBus", bus_name="org.freedesktop.DBus", interface="org.freedesktop.DBus")
        ask = open_dbus_connection(bus="SESSION")       # a monitor can't send, so a second connection asks for pids
        mon = open_dbus_connection(bus="SESSION")
        try:
            rule = "type='method_call',interface='org.freedesktop.Notifications',member='Notify'"
            mon.send_and_get_reply(new_method_call(DBusAddress("/org/freedesktop/DBus", bus_name="org.freedesktop.DBus",
                interface="org.freedesktop.DBus.Monitoring"), "BecomeMonitor", "asu", ([rule], 0)), timeout=3)
            while True:
                msg = mon.receive()
                if msg.header.fields.get(HeaderFields.member) != "Notify" or len(msg.body) < 5 or msg.body[0] != NOTICE_APP:
                    continue
                try:
                    pid = ask.send_and_get_reply(new_method_call(bus, "GetConnectionUnixProcessID", "s",
                                                 (msg.header.fields.get(HeaderFields.sender),)), timeout=2).body[0]
                    acct = account_of_args(args_of(pid))
                except Exception:
                    acct = "personal"
                with self.lock:
                    self.by_account.setdefault(acct, []).append(
                        {"title": clip(str(msg.body[3]), 100), "body": clip(str(msg.body[4]), 100), "t": round(time.time(), 1)})
        finally:
            mon.close(); ask.close()


def args_of(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
    except OSError:
        return []


def report(at, notices=None):
    copies, trusted = [], True
    for ref in at.apps():
        at.nodes = 0
        try:
            frames = [at.fetch(f) for f in at.children(ref)]
        except Exception:
            continue                                   # the app quit while we read it
        if not exposed(frames):
            trusted = False
            continue
        try:
            acct = account_of_args(args_of(at.pid(ref[0])))
        except Exception:
            acct = "personal"
        copies.append(dict(scan(frames), account=acct, notices=notices.recent(acct) if notices else []))
    return {"trusted": trusted, "copies": copies}


def post(body):
    req = urllib.request.Request(ENDPOINT, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=1).close()
    except Exception:
        pass                                           # bridge not running: try again next round


def main():
    once = "--once" in sys.argv
    at, last_body, last_sent, warned = None, b"", 0.0, False
    notices = None if once else Notices()
    while True:
        t0 = time.time()
        try:
            at = at or Atspi()
            rep = report(at, notices)
        except Exception as e:
            print(f"can't read the accessibility bus: {e}", file=sys.stderr, flush=True)
            if at:
                try: at.close()
                except Exception: pass
            at, rep = None, None
            if once:
                sys.exit(1)
        if rep is not None:
            if not rep["trusted"] and not warned:
                print("the Claude app shows no page content: start it with --force-renderer-accessibility "
                      "(tools/install_bridge_linux.sh sets that up in its launcher)", file=sys.stderr, flush=True)
            warned = not rep["trusted"]
            if once:
                print(json.dumps(rep, indent=1, ensure_ascii=False))
                print(f"({time.time() - t0:.2f} s)", file=sys.stderr)
                return
            body = json.dumps(rep, sort_keys=True).encode()
            if body != last_body or time.time() - last_sent > RESEND:
                post(body); last_body, last_sent = body, time.time()
        time.sleep(max(0.2, EVERY - (time.time() - t0)))


if __name__ == "__main__":
    main()
