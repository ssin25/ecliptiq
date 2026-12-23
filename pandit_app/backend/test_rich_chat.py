import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

import astro_generalizer as astro
import multi_user_agent as agent
from db import MultiUserDB
from visuals import drop_unsourced_charts, format_guide, plain_text, visual_from_tool

OWNER = dict(full_name="Example Person", gender="O", birth_place="London", birth_lat=51.5, birth_lon=-0.1,
             birth_tz_offset=0, rectified_dob_iso="1997-01-03T10:00:00", current_city="London",
             current_lat=51.5, current_lon=-0.1, current_tz_offset=0, current_tz_name="Europe/London",
             natal_charter_text="Moon 12.5")


class RichChatTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = MultiUserDB(Path(tmp.name) / "test.db")
        self.uid = self.db.get_or_create_user_by_email("test@example.invalid")["id"]
        self.enterContext(patch.object(self.db, "get_birth_profile", return_value=OWNER))
        self.enterContext(patch.object(astro.jme, "_CACHE_DIR", Path(tmp.name)))
        self.enterContext(patch.object(agent, "schedule_async_thematic_update"))

    def ask(self, text, reply, plan):
        seen = {}

        def create(**kw):
            seen.update(kw)
            return [NS(event_type="step.delta", delta=NS(type="text", text=reply))]

        client = NS(interactions=NS(create=create))
        base = dict(label="Test", thinking="low", deep=False, themes=[], tools=[], new_person=None,
                    start_date="2026-12-23", days=3)
        with patch.object(agent, "_get_genai_client", return_value=client):
            if plan is None:
                events = list(agent.stream_pandit_for_user(self.db, self.uid, text))
            else:
                with patch.object(agent, "_plan_user_query", return_value={**base, **plan}):
                    events = list(agent.stream_pandit_for_user(self.db, self.uid, text))
        return events, seen

    def test_charts_match_engine_reports(self):
        day = datetime(2026, 12, 23)
        text = astro.run_user_astro_tool(OWNER, "micro_pulse", {"date": "2026-12-23", "days": 4})
        name, data = visual_from_tool("micro_pulse", text)
        raw = astro.jps.compute_micro_pulse(astro.build_engine_profile(OWNER), day, 4)
        self.assertEqual(name, "pulse")
        self.assertEqual([(d["score"], d["slices"]) for d in data["days"]], [(d["day_score"], list(d["slices"])) for d in raw])
        sky = astro.run_user_astro_tool(OWNER, "ephemeris", {"date": "2026-12-23", "days": 4})
        for d in data["days"]:
            self.assertIn(f"Local Rahu Kaal: {d['pause']}", sky)

        span = {"start_date": "2026-12-23", "end_date": "2027-02-23", "step": 30}
        profile = astro.build_engine_profile(OWNER)
        first = astro.jps.evaluate_domains_at(profile, day, 30)
        for domain in ("career", "all"):
            _, data = visual_from_tool("domain_scan", astro.run_user_astro_tool(OWNER, "domain_scan", {**span, "domain": domain}))
            self.assertEqual(len(data["rows"]), 3)
            row = data["rows"][0]
            got = [row["gain"], row["risk"]] if domain == "career" else row["areas"][0]
            self.assertEqual(got, [round(first["career"]["gain"], 1), round(first["career"]["risk"], 1)])

    def test_unsourced_charts_are_removed(self):
        good = "```chart\ntype: line\nx: Jan 1, Feb 99\nGain: 6.1, 4\n```\n"
        bad = "```chart\nx: Jan\nGain: 7.7\n```\n"
        self.assertEqual(drop_unsourced_charts(f"A\n{good}B\n{bad}C", "6.1 and 4.0"), f"A\n{good}B\nC")
        self.assertEqual(plain_text("Hi\n\n{{pulse}}\n\nBye"), "Hi\n\n\n\nBye")
        self.assertNotIn("{{pulse}}", format_guide({}))

    def test_silent_model_is_replaced(self):
        release, calls = threading.Event(), []
        self.addCleanup(release.set)

        def create(model, **_):
            calls.append(model)
            yield NS(event_type="step.delta", delta=NS(type="text", text="Half" if len(calls) == 1 else "Whole answer"))
            if len(calls) == 1:
                release.wait(5)

        plan = dict(tier="daily_check", label="Test", thinking="low", deep=False, themes=[], tools=[],
                    new_person=None, start_date="2026-12-23", days=3)
        with patch.object(agent, "MODEL_SILENCE_LIMIT_S", 0.2), patch.object(agent, "_plan_user_query", return_value=plan), \
                patch.object(agent, "_get_genai_client", return_value=NS(interactions=NS(create=create))):
            events = list(agent.stream_pandit_for_user(self.db, self.uid, "How is today?"))
        self.assertEqual(len(calls), 2)
        self.assertTrue(any(e.get("reset") for e in events))
        self.assertEqual(events[-1]["text"], "Whole answer")

    def test_routing_without_the_classifier(self):
        now = datetime(2026, 12, 23, 13, 0)
        cases = {
            "Map my career and wealth windows over the next 6 months.": ("long_term_macro", "domain_scan"),
            "What does 2027 look like for money?": ("long_term_macro", "domain_scan"),
            "Which dates are best for a trip?": ("short_window", "meso_cluster"),
            "How is my week?": ("daily_check", "micro_pulse"),
            "How can my wife and I talk better?": ("relationship_or_person", "micro_pulse"),
        }
        with patch.object(agent, "_get_genai_client", side_effect=TimeoutError):
            for text, (tier, tool) in cases.items():
                plan = agent._plan_user_query(text, now)
                self.assertEqual(plan["tier"], tier, text)
                self.assertIn(tool, [name for name, _ in plan["tools"]], text)

    def test_reply_keeps_its_chart_and_followup_sees_it(self):
        events, _ = self.ask("How is today?", "Go gently.\n\nRest early.",
                             dict(tier="daily_check", tools=[("micro_pulse", {"date": "2026-12-23", "days": 3})]))
        done = events[-1]
        self.assertEqual(done["text"], "Go gently.\n\n{{pulse}}\n\nRest early.")
        saved = self.db.get_recent_chat_messages(self.uid)[-1]
        self.assertEqual(saved["meta"]["visuals"], done["visuals"])
        self.assertEqual(len(saved["meta"]["visuals"]["pulse"]["days"]), 3)

        long_reply = "Start. " + "detail " * 200 + "FINAL POINT"
        self.db.append_chat_message(self.uid, "pandit", long_reply, meta={"visuals": saved["meta"]["visuals"]})
        events, sent = self.ask("Show that as a table", "| A | B |\n|---|---|\n| 1 | 2 |", None)
        self.assertIn("FINAL POINT", sent["input"])
        self.assertIn("{{pulse}} :", sent["system_instruction"])
        self.assertNotIn("{{pulse}}", events[-1]["text"])


if __name__ == "__main__":
    unittest.main()
