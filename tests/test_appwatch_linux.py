"""Tests for the Linux app watcher's scan (tools/appwatch_linux.py), on trees shaped like the ones
the Claude desktop app shows over AT-SPI. Nothing here touches D-Bus: the trees are plain dicts.

Run with the bridge's own Python:  ~/.desk-buddy/venv/bin/python -m unittest discover -s tests -v
"""
import importlib.util, os, unittest

_spec = importlib.util.spec_from_file_location(
    "appwatch_linux", os.path.join(os.path.dirname(__file__), "..", "tools", "appwatch_linux.py"))
aw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(aw)


def n(role, name="", *kids):
    return {"role": role, "name": name, "kids": list(kids)}


def chat_frame(title="Causes of war - Claude", streaming=True):
    """A Chat page as the app shows it: mode switch, sidebar row with a badge, a message, status, composer."""
    return n("frame", "Claude", n("panel", "",
        n("document web", ""),                                       # the empty helper view
        n("document web", title,
            n("panel", "Mode", n("radio button", "Claude"), n("radio button", "Code")),
            n("landmark", "Sidebar",
                n("button", "Causes of war Running", n("static", "Causes of war"), n("statusbar", "Running")),
                n("button", "Older chat", n("static", "Older chat")),
                n("button", "Usage: Weekly · all models: 8%, Resets Fri 5:00 AM")),
            n("panel", "Chat messages",
                n("article", "Message 1 of 2", n("static", "Is this still running? Needs your input")),
                n("article", "Currently streaming message",
                    n("button", "Listing the causes of war running", n("static", "running")))),
            n("statusbar", "", *( [n("static", "Claude is responding")] if streaming else [] )),
            n("button", "Stop response" if streaming else "Send message"))))


class Scan(unittest.TestCase):
    def test_a_streaming_chat(self):
        s = aw.scan([chat_frame()])
        self.assertEqual(list(s["pages"]), ["Causes of war - Claude"])           # the untitled view is no page
        pg = s["pages"]["Causes of war - Claude"]
        self.assertIn("Stop response", pg["buttons"])
        self.assertIn("Claude is responding", pg["statuses"])                     # text from inside the region
        self.assertEqual(s["sidebar"], [{"row": "Causes of war", "status": "Running"}])
        self.assertEqual(s["tabs"], ["Claude", "Code"])
        self.assertIn("Usage: Weekly · all models: 8%, Resets Fri 5:00 AM", s["labels"])

    def test_message_text_stays_out_of_the_labels(self):
        labels = aw.scan([chat_frame()])["labels"]
        self.assertFalse([l for l in labels if "Needs your input" in l or l == "running"], labels)

    def test_code_transcript_text_stays_out_of_the_labels(self):
        code = n("frame", "Claude", n("document web", "Linux bridge - Claude Code",
                 n("static", "I also fixed a usage bug in the bridge."), n("static", "Running"),
                 n("button", "Usage: 13% of 5-hour limit, Resets at 9:40 PM")))
        self.assertEqual(aw.scan([code])["labels"], ["Usage: 13% of 5-hour limit, Resets at 9:40 PM"])

    def test_code_pages_only_give_tabs_and_labels(self):
        code = n("frame", "Claude", n("document web", "Linux bridge - Claude Code",
                 n("radio button", "Code"), n("button", "Stop"), n("statusbar", "Running"),
                 n("button", "Usage: Weekly · all models: 8%")))
        s = aw.scan([code])
        self.assertEqual(s["pages"], {})
        self.assertEqual(s["sidebar"], [])
        self.assertEqual(s["tabs"], ["Code"])
        self.assertEqual(s["labels"], ["Usage: Weekly · all models: 8%"])

    def test_exposed_needs_page_content(self):
        self.assertTrue(aw.exposed([chat_frame()]))
        self.assertFalse(aw.exposed([n("frame", "Claude"), n("frame", "")]))      # started without the flag

    def test_account_from_launch_arguments(self):
        self.assertEqual(aw.account_of_args(["/usr/lib/claude-desktop/claude-desktop", "--force-renderer-accessibility"]), "personal")
        self.assertEqual(aw.account_of_args(["claude-desktop", "--user-data-dir=/home/x/.config/Claude-Work"]), "work")


class WithTheBridge(unittest.TestCase):
    """The scan feeds the bridge's AppPages rules unchanged."""

    def setUp(self):
        import tempfile
        os.environ.setdefault("DESKBUDDY_HOME", tempfile.mkdtemp(prefix="deskbuddy-test-"))
        spec = importlib.util.spec_from_file_location(
            "buddy_bridge", os.path.join(os.path.dirname(__file__), "..", "tools", "buddy_bridge.py"))
        self.bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.bridge)
        self.seen = []
        bridge = self

        class FakeBuddy:
            def external(self, key, state, **kw): bridge.seen.append((key, state))
            def forget(self, key): bridge.seen.append((key, "forget"))
            def set_usage(self, rl, **kw): bridge.seen.append(("usage", rl))
        self.pages = self.bridge.AppPages(FakeBuddy())

    def feed(self, frame):
        self.pages.snapshot({"trusted": True, "copies": [dict(aw.scan([frame]), account="personal")]})

    def test_streaming_chat_is_working_then_done(self):
        self.feed(chat_frame())
        self.assertIn(("app:Causes of war", "working"), self.seen)
        self.assertIn(("usage", {"seven_day": {"used_percentage": 8.0, "resets_at": None}}), self.seen)
        self.seen.clear()
        frame = chat_frame(streaming=False)
        frame["kids"][0]["kids"][1]["kids"][1]["kids"][0] = n("button", "Causes of war", n("static", "Causes of war"))  # badge gone
        self.feed(frame)
        self.assertIn(("app:Causes of war", "done"), self.seen)

    def test_a_needs_you_notice_alerts_until_the_app_is_seen(self):
        import time, types
        self.pages.buddy.focus = types.SimpleNamespace(front=False, account=None)
        frame = chat_frame()                      # the hidden window's tree still says it's responding
        note = {"title": "Causes of war", "body": "Claude needs your input to continue", "t": time.time()}
        self.pages.snapshot({"trusted": True, "copies": [dict(aw.scan([frame]), account="personal", notices=[note])]})
        self.assertIn(("app:Causes of war", "alert"), self.seen)
        self.seen.clear()
        self.pages.buddy.focus.front, self.pages.buddy.focus.account = True, "personal"   # you switch to it
        self.pages.snapshot({"trusted": True, "copies": [dict(aw.scan([frame]), account="personal", notices=[note])]})
        self.assertIn(("app:Causes of war", "working"), self.seen)                     # the tree rules again

    def test_other_notices_and_other_accounts_dont_alert(self):
        import time, types
        self.pages.buddy.focus = types.SimpleNamespace(front=True, account="work")      # the work copy is in front
        notes = [{"title": "Done chat", "body": "Claude finished responding", "t": time.time()},
                 {"title": "Causes of war", "body": "Claude needs your input to continue", "t": time.time() - 1}]
        self.pages.snapshot({"trusted": True, "copies": [dict(aw.scan([chat_frame(streaming=False)]), account="personal", notices=notes)]})
        self.assertNotIn(("app:Done chat", "alert"), self.seen)
        self.assertIn(("app:Causes of war", "alert"), self.seen)                       # personal copy unseen

    def test_the_five_hour_label_wording(self):
        code = n("frame", "Claude", n("document web", "Linux bridge - Claude Code",
                 n("button", "Usage: 13% of 5-hour limit, Resets at 9:40 PM")))
        self.feed(code)
        self.assertIn(("usage", {"five_hour": {"used_percentage": 13.0, "resets_at": None}}), self.seen)


if __name__ == "__main__":
    unittest.main()
