import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as api
import astro_generalizer as astro
import multi_user_agent as agent
from db import MultiUserDB


class OrbitTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = MultiUserDB(Path(tmp.name) / "test.db")
        self.uid = self.db.get_or_create_user_by_email("test@example.invalid")["id"]
        self.owner = dict(full_name="Example", gender="O", birth_place="London", birth_lat=51.5,
                          birth_lon=-0.1, birth_tz_offset=0, current_tz_name="Europe/London",
                          rectified_dob_iso="1997-01-03T10:00:00", current_city="London",
                          natal_charter_text="Example chart")
        self.enterContext(patch.object(api, "db", self.db))
        self.enterContext(patch.object(self.db, "get_birth_profile", return_value=self.owner))
        self.enterContext(patch.object(astro.jme, "_CACHE_DIR", Path(tmp.name)))
        self.enterContext(patch.dict(api.app.dependency_overrides, {api.get_current_user_id: lambda: self.uid}))
        self.client = self.enterContext(TestClient(api.app))
        self.fields = dict(name="Ari", relationship="Family mentor", gender="O", birth_place="London",
                           birth_lat=51.5, birth_lon=-0.1, dob_date="1985-01-15",
                           dob_time="07:55:12", uncertainty_minutes=1, notes="Family record")

    def save(self, **updates):
        res = self.client.post("/api/circle", json={**self.fields, **updates})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["person"]

    def test_calibration_reload_edit_and_ask(self):
        events = [
            dict(category="other:career_breakthrough", event_date="2010-01-29",
                 title="First contract", notes="at 8 pm"),
            dict(category="other", event_date="2012-01-01", title="Festival", notes=""),
        ]
        with patch("db.resolve_gemini_api_key", side_effect=AssertionError("Cloud call")):
            saved = self.save(life_events=events)
        self.assertEqual(saved["birth_tz_offset"], 0)
        self.assertIsNone(saved["spark_score"])
        self.assertEqual(saved["dob_iso"], "1985-01-15T07:55:12")
        loaded, = self.client.get("/api/circle").json()["people"]
        self.assertEqual(loaded, saved)
        self.assertEqual(set(saved["natal_summary"]["divisions"]), {"D9", "D10", "D7", "D4"})
        self.assertIn("house", saved["natal_summary"]["planets"]["Moon"])
        meta = loaded["natal_summary"]["orbit"]
        self.assertEqual(meta["life_events"], events)
        self.assertEqual(meta["working_dob_iso"], loaded["dob_iso"])
        report = meta["report"]
        self.assertGreater(report["seconds_evaluated"], 0)
        self.assertEqual(len(report["event_matches"]), 1)
        self.assertEqual(report["event_matches"][0]["date"], "2010-01-29 20:00")
        self.assertEqual(report["context_only"], events[1:])
        edited = self.save(id=loaded["id"], name="Ariel", life_events=events, use_estimate=True)
        self.assertEqual(edited["id"], loaded["id"])
        self.assertEqual(edited["natal_summary"]["orbit"]["working_dob_iso"],
                         report["rectified_dob"].replace(" ", "T"))
        for query in ["my family mentor", "Ariel's chart"]:
            self.assertEqual(self.db.resolve_contacts_mentioned(self.uid, query), [edited])
        self.assertEqual(self.db.resolve_contacts_mentioned(self.uid, "Ari"), [])
        with patch.object(agent, "_plan_user_query", return_value={
                "tier": "relationship_or_person", "label": "Orbit", "thinking": "medium",
                "themes": [], "tools": [], "start_date": "2026-12-23", "days": 7}):
            turn = agent.stream_pandit_for_user(self.db, self.uid, "my family mentor")
            self.assertEqual(next(turn)["kind"], "intent")
            self.assertIn("Ariel", next(turn)["name"])
            self.assertEqual(next(turn)["kind"], "tool_done")
            turn.close()
        self.assertEqual(self.client.delete("/api/circle/" + edited["id"]).status_code, 200)
        self.assertEqual(self.client.get("/api/circle").json()["people"], [])

    def test_unknown_time_and_invalid_events(self):
        contact = self.save(time_known=False, dob_time=None)
        self.assertFalse(contact["lagna_sign"])
        self.assertTrue(contact["moon_nakshatra"])
        self.assertIsNone(contact["spark_score"])
        self.assertIn("time unknown", astro.evaluate_contact_live_report(self.owner, contact, datetime.now()))
        for change in [dict(dob_time=None), dict(relationship="other"),
                       dict(life_events=[dict(category="other", event_date="2020-01-01")]),
                       dict(life_events=[dict(category="childbirth", event_date="2020-02-31")])]:
            self.assertEqual(self.client.post("/api/circle", json={**self.fields, **change}).status_code, 422)

    def test_owner_scope_and_duplicate_names(self):
        original = self.save(relationship="father")
        self.assertEqual(self.client.post("/api/circle", json=self.fields).status_code, 409)
        other = self.db.get_or_create_user_by_email("other@example.invalid")["id"]
        self.assertEqual(self.db.list_inner_circle(other), [])
        with self.assertRaises(LookupError):
            self.db.upsert_inner_circle_person(other, original)
        self.assertEqual(self.db.resolve_contacts_mentioned(self.uid, "dad"), [original])
        self.assertEqual(self.db.resolve_contacts_mentioned(self.uid, "my grandfather"), [])
        other_parent = self.save(name="Jo", relationship="mother")
        self.assertCountEqual(self.db.resolve_contacts_mentioned(self.uid, "mom and dad"), [original, other_parent])


if __name__ == "__main__":
    unittest.main()
