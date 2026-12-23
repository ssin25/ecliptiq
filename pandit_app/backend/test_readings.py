import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as api
import astro_generalizer as astro
import insights
import multi_user_agent as agent
import readings
from db import MultiUserDB

OWNER = dict(
    full_name="Example Person", gender="M", birth_place="London", birth_lat=51.5, birth_lon=-0.1,
    birth_tz_offset=0, rectified_dob_iso="1997-01-03T10:00:00", current_city="New Delhi",
    current_lat=28.6139, current_lon=77.2090, current_tz_offset=5.5, current_tz_name="Asia/Kolkata",
    natal_charter_text="Moon 12.5",
)

PLAIN = dict(
    headline="Keep the week simple", story="The middle of the week tends to be calmer than its edges.",
    work="Save the demanding tasks for your best morning.", people="An evening with friends may suit you.",
    rest="Leave one day free of plans.", question="What would make this week feel finished?",
)


def minutes(clock):
    h, m = clock.split(":")
    return int(h) * 60 + int(m)


class ReadingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = MultiUserDB(Path(tmp.name) / "test.db")
        self.uid = self.db.get_or_create_user_by_email("reader@example.invalid")["id"]
        self.enterContext(patch.object(api, "db", self.db))
        self.enterContext(patch.object(self.db, "get_birth_profile", return_value=OWNER))
        self.enterContext(patch.object(astro.jme, "_CACHE_DIR", Path(tmp.name)))
        self.enterContext(patch.dict(api.app.dependency_overrides, {api.get_current_user_id: lambda: self.uid}))
        self.client = self.enterContext(TestClient(api.app))

    def model(self, change=None):
        """A stand-in for the writer."""
        text = json.dumps({**PLAIN, **(change or {})})
        return NS(interactions=NS(create=lambda **_: NS(output_text=text)))

    def test_almanac_matches_published_panchang(self):
        """Drik Panchang, New Delhi, 23 Dec 2026."""
        a = insights.almanac(OWNER, datetime(2026, 12, 23, 12))
        self.assertLessEqual(abs(minutes(a["sunrise"]) - minutes("07:11")), 1)
        self.assertLessEqual(abs(minutes(a["sunset"]) - minutes("17:30")), 1)
        self.assertTrue(a["choghadiya"] and all(c["use"] for c in a["choghadiya"]))
        self.assertEqual([x["name"] for x in a["limbs"]][:2], ["Tithi", "Nakshatra"])

    def test_periods_cover_whole_weeks_months_and_years(self):
        week = self.client.get("/api/insights/week").json()
        self.assertEqual([len(week["days"]), datetime.fromisoformat(week["days"][0]["iso"]).weekday()], [7, 6])
        self.assertTrue(all(d["pause"] and d["theme"] for d in week["days"]))
        today = next(d for d in week["days"] if d["iso"] == week["today"])
        self.assertEqual(today["pause"], insights.almanac(OWNER, datetime.fromisoformat(week["today"]))["rahu_kaal"].replace("–", "-"))
        month = self.client.get("/api/insights/month?offset=1").json()
        self.assertEqual(month["days"][0]["iso"][-2:], "01")
        self.assertGreaterEqual(len(month["days"]), 28)
        year = self.client.get("/api/insights/year").json()
        self.assertEqual(len(year["outlook"]["rows"]), 12)
        self.assertEqual(self.client.get("/api/insights/week?offset=99").status_code, 422)
        self.assertEqual(self.client.get("/api/insights/decade").status_code, 404)

    def test_a_plan_appears_only_in_the_period_of_its_own_date(self):
        plan = {"title": "Launch", "crux": "", "status": "active", "entities": {"dates": ["2027-05-17", datetime.now().strftime("%Y-%m-%d")]}}
        with patch.object(self.db, "list_chat_essences", return_value=[plan]):
            self.assertEqual(self.client.get("/api/insights/month").json()["plans"], [])

    def test_portrait_has_every_section_and_continuous_chapters(self):
        p = self.client.get("/api/insights/portrait").json()
        self.assertTrue(all(p["text"][x["key"]] for x in p["traits"] + p["areas"]))
        self.assertEqual(len(p["checks"]), 3)
        self.assertEqual(sum(c["state"] == "now" for c in p["chapters"]["main"]), 1)
        for group in p["chapters"].values():
            self.assertTrue(all(a["end"] == b["start"] for a, b in zip(group, group[1:])))

    def test_text_that_goes_beyond_the_facts_is_rejected(self):
        reading, _ = readings.gather(self.db, self.uid, "week")
        good = PLAIN
        self.assertFalse(readings.problem_with(good, "week", reading["facts"]))
        slow = next(d for d in reading["days"] if d["pace"] != "weak")["label"].split()[0]
        full = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday"}[slow]
        for bad in (f"{full} is a weak day.", "Your luck peaks at 97 percent.", "Everything turns on 31 August."):
            self.assertTrue(readings.problem_with({**good, "story": good["story"] + " " + bad}, "week", reading["facts"]), bad)

    def test_a_planet_cannot_be_sent_the_wrong_way(self):
        facts = ["25 Jan 2027: Jupiter enters Cancer again, moving backward.", "13 Apr 2027: Jupiter turns direct."]
        say = lambda line: readings.problem_with({**PLAIN, "story": line + " Keep plans simple for now."}, "week", facts)
        self.assertIn("Jupiter", say("Jupiter moves forward in January."))
        self.assertEqual(say("Jupiter moves backward in January."), "")
        self.assertEqual(say("Jupiter turns direct in April."), "")
        facts.append("10 Jan 2027: Mercury enters Capricorn. Mars turns retrograde.")
        self.assertEqual(say("Mercury enters Capricorn while Mars turns retrograde."), "")

    def test_written_text_is_saved_reported_exported_and_deleted(self):
        with patch.object(agent, "_get_genai_client", return_value=self.model({"headline": "Keep the week simple"})) as client:
            first = self.client.post("/api/insights/write", json={"kind": "week"}).json()
            self.assertEqual([first["written"], first["text"]["headline"]], [True, "Keep the week simple"])
            self.client.post("/api/insights/write", json={"kind": "week"})
            self.assertEqual(client.call_count, 1)
        shown = self.client.get("/api/insights/week").json()
        self.assertTrue(shown["written"])

        sent = {"source": "week", "content": "Keep the week simple", "reason": "Something else", "period": shown["key"]}
        self.assertEqual(self.client.post("/api/report", json=sent).status_code, 200)
        self.assertFalse(self.client.get("/api/insights/week").json()["written"])
        self.assertIn("Keep the week simple", json.dumps(self.db.export_user_data(self.uid), default=str))
        self.db.delete_user_account(self.uid)
        with self.db._connect() as c:
            self.assertEqual(c.execute("SELECT (SELECT COUNT(*) FROM readings) + (SELECT COUNT(*) FROM ai_reports)").fetchone()[0], 0)

    def test_draft_is_kept_when_the_writer_fails_or_invents(self):
        for client in (None, self.model({"story": "On 31 August you will win 97 prizes."})):
            with patch.object(agent, "_get_genai_client", return_value=client):
                self.assertFalse(self.client.post("/api/insights/write", json={"kind": "week"}).json()["written"])


if __name__ == "__main__":
    unittest.main()
