import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as api
import astro_generalizer as astro
import auth_service
import multi_user_agent as agent
from db import MultiUserDB, utc_now
from thematic_memory import (
    analyze_exchange_sync,
    enqueue_unanalyzed_backlog,
    retrieve_query_memory_bundle,
)

OWNER = dict(
    full_name="Example Person",
    gender="M",
    birth_place="London",
    birth_lat=51.5,
    birth_lon=-0.1,
    birth_tz_offset=0,
    rectified_dob_iso="1997-01-03T10:00:00",
    current_city="London",
    current_lat=51.5,
    current_lon=-0.1,
    current_tz_offset=0,
    current_tz_name="Europe/London",
    natal_charter_text="Moon 12.5",
)


class EssenceMemoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = MultiUserDB(Path(tmp.name) / "test.db")
        self.uid = self.db.get_or_create_user_by_email("essence@example.invalid")["id"]
        self.other_uid = self.db.get_or_create_user_by_email("other@example.invalid")["id"]
        self.enterContext(patch.object(api, "db", self.db))
        self.enterContext(patch.object(self.db, "get_birth_profile", return_value=OWNER))
        self.enterContext(patch.object(astro.jme, "_CACHE_DIR", Path(tmp.name)))
        self.enterContext(patch.dict(api.app.dependency_overrides, {api.get_current_user_id: lambda: self.uid}))
        self.client = self.enterContext(TestClient(api.app))

    def test_essence_extraction_consolidation_and_identifier_search(self):
        u1 = self.db.append_chat_message(
            self.uid,
            "user",
            "How is the trip going to be for me and my wife and daughter to Shimla in 2026-12?",
            intent_tier="short_window",
            themes=["core_identity", "travel_relocation", "family_relationships"],
        )
        p1 = self.db.append_chat_message(
            self.uid,
            "pandit",
            "Start early before midday, as ==morning travel keeps the hill drive calm==.\n\n{{pulse}}",
            intent_tier="short_window",
            themes=["core_identity", "travel_relocation", "family_relationships"],
        )
        ess1 = analyze_exchange_sync(
            self.db,
            self.uid,
            "How is the trip going to be for me and my wife and daughter to Shimla in 2026-12?",
            "Start early before midday, as ==morning travel keeps the hill drive calm==.\n\n{{pulse}}",
            ["core_identity", "travel_relocation", "family_relationships"],
            intent_tier="short_window",
            msg_ids=[u1, p1],
            created_at_iso="2026-12-23T08:00:00+00:00",
            allow_llm=False,
        )
        self.assertIsNotNone(ess1)
        self.assertEqual(ess1["primary_theme"], "travel_relocation")
        self.assertEqual(ess1["user_intent"], "trip_planning")
        self.assertIn("Shimla", ess1["entities"]["places"])
        self.assertIn("#shimla", ess1["identifiers"])
        self.assertEqual(ess1["takeaway"], "morning travel keeps the hill drive calm")
        self.assertEqual(ess1["turn_count"], 1)

        # Follow-up on the same trip merges into the existing essence_key and increments turn_count
        u2 = self.db.append_chat_message(
            self.uid,
            "user",
            "What if we drive to Shimla a day later with my wife?",
            intent_tier="short_window",
            themes=["travel_relocation", "family_relationships"],
        )
        p2 = self.db.append_chat_message(
            self.uid,
            "pandit",
            "Leaving Thursday morning is ==steadier than late evening==.",
            intent_tier="short_window",
            themes=["travel_relocation", "family_relationships"],
        )
        ess2 = analyze_exchange_sync(
            self.db,
            self.uid,
            "What if we drive to Shimla a day later with my wife?",
            "Leaving Thursday morning is ==steadier than late evening==.",
            ["travel_relocation", "family_relationships"],
            intent_tier="short_window",
            msg_ids=[u2, p2],
            allow_llm=False,
        )
        self.assertEqual(ess2["essence_key"], ess1["essence_key"])
        self.assertEqual(ess2["turn_count"], 2)

        # Idempotent re-analysis of same message IDs does not double-increment turn_count
        ess_idem = analyze_exchange_sync(
            self.db,
            self.uid,
            "What if we drive to Shimla a day later with my wife?",
            "Leaving Thursday morning is ==steadier than late evening==.",
            ["travel_relocation", "family_relationships"],
            intent_tier="short_window",
            msg_ids=[u2, p2],
            allow_llm=False,
        )
        self.assertEqual(ess_idem["turn_count"], 2)

        # Add a second distinct career essence
        analyze_exchange_sync(
            self.db,
            self.uid,
            "When is my strongest window to get promoted or switch roles in 2027?",
            "==Mid-2027 carries the strongest career support== for role expansion.",
            ["career_work"],
            intent_tier="long_term_macro",
            allow_llm=False,
        )

        # 1. Exact #tag lookup
        hits_tag = self.db.search_chat_essences(self.uid, "#shimla")
        self.assertEqual(hits_tag[0]["essence_key"], ess1["essence_key"])
        self.assertIn("#shimla", hits_tag[0]["matched_identifiers"])

        # 2. Synonym lookup ('spouse' + 'vacation' matches wife + trip)
        hits_syn = self.db.search_chat_essences(self.uid, "how will my spouse enjoy the hill vacation?")
        self.assertEqual(hits_syn[0]["essence_key"], ess1["essence_key"])

        # 3. Stemmed lookup ('promotion' matches 'promoted')
        hits_stem = self.db.search_chat_essences(self.uid, "any update on my promotion window?")
        self.assertEqual(hits_stem[0]["primary_theme"], "career_work")

        # 4. Survives raw chat pruning after 30 days
        future_cutoff = (utc_now() + timedelta(days=1)).isoformat()
        with self.db._connect() as conn:
            conn.execute("DELETE FROM chat_messages WHERE user_id = ? AND created_at < ?", (self.uid, future_cutoff))
        self.assertEqual(self.db.get_recent_chat_messages(self.uid), [])
        bundle = retrieve_query_memory_bundle(self.db, self.uid, ["travel_relocation"], query_text="Shimla drive")
        self.assertIn("Shimla", bundle["context_text"])
        self.assertEqual(bundle["matched_essences"][0]["essence_key"], ess1["essence_key"])

    def test_backlog_catchup_and_memory_api_endpoints(self):
        # Insert unanalyzed historical chat turns + a casual greeting
        self.db.append_chat_message(self.uid, "user", "hi", intent_tier="casual_chat")
        self.db.append_chat_message(self.uid, "pandit", "Hello!", intent_tier="casual_chat")
        self.db.append_chat_message(
            self.uid,
            "user",
            "How is our trip to Mukteshwar with my daughter?",
            intent_tier="short_window",
            themes=["travel_relocation", "family_relationships"],
        )
        self.db.append_chat_message(
            self.uid,
            "pandit",
            "==Keep the afternoon flexible== and start early.",
            intent_tier="short_window",
            themes=["travel_relocation", "family_relationships"],
        )
        self.assertEqual(self.db.count_unanalyzed_turns(self.uid), 1)

        processed = enqueue_unanalyzed_backlog(self.db, user_id=self.uid, sync=True, allow_llm=False)
        self.assertEqual(processed, 1)
        self.assertEqual(self.db.count_unanalyzed_turns(self.uid), 0)

        mem = self.client.get("/api/memory").json()
        self.assertEqual(len(mem["essences"]), 1)
        eid = mem["essences"][0]["id"]
        self.assertTrue(any(t["tag"] == "#mukteshwar" for t in mem["top_identifiers"]))

        # Search API
        srch = self.client.get("/api/memory/search?q=mukteshwar").json()
        self.assertEqual(len(srch["essences"]), 1)
        self.assertGreaterEqual(len(srch["messages"]), 1)

        # Pin & status patch + owner isolation
        patched = self.client.patch(f"/api/memory/essences/{eid}", json={"pinned": True, "status": "resolved"})
        self.assertEqual(patched.status_code, 200)
        self.assertTrue(patched.json()["essence"]["pinned"])
        self.assertEqual(patched.json()["essence"]["status"], "resolved")
        self.assertEqual(self.db.delete_chat_essence(self.other_uid, eid), 0)

        # Delete essence
        deleted = self.client.delete(f"/api/memory/essences/{eid}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/api/memory").json()["essences"], [])

    def test_multi_role_orbit_and_recalled_essence_in_stream(self):
        # Save both spouse and child in Orbit
        for nm, rel, dt in (("Meera", "spouse", "1996-05-12"), ("Aanya", "child", "2023-08-19")):
            res = self.client.post(
                "/api/circle",
                json=dict(
                    name=nm,
                    relationship=rel,
                    gender="F",
                    birth_place="London",
                    birth_lat=51.5,
                    birth_lon=-0.1,
                    dob_date=dt,
                    dob_time="09:15:00",
                    uncertainty_minutes=3,
                ),
            )
            self.assertEqual(res.status_code, 200, res.text)

        # Seed a prior trip essence so stream_pandit_for_user recalls it
        analyze_exchange_sync(
            self.db,
            self.uid,
            "Planning a family drive to Shimla with my wife and daughter",
            "==Morning departure works best==.",
            ["travel_relocation", "family_relationships"],
            intent_tier="short_window",
            allow_llm=False,
        )

        seen_input = {}

        def fake_create(**kw):
            seen_input.update(kw)
            return [NS(event_type="step.delta", delta=NS(type="text", text="Smooth morning window.\n\nRest early."))]

        plan = dict(
            tier="short_window",
            label="Short-Window Telemetry",
            thinking="low",
            deep=False,
            themes=["core_identity", "travel_relocation", "family_relationships"],
            tools=[("micro_pulse", {"date": "2026-12-23", "days": 3})],
            new_person=None,
            start_date="2026-12-23",
            days=3,
        )
        with patch.object(agent, "_plan_user_query", return_value=plan), \
                patch.object(agent, "_get_genai_client", return_value=NS(interactions=NS(create=fake_create))), \
                patch.object(agent, "schedule_async_thematic_update") as sched_mock:
            events = list(
                agent.stream_pandit_for_user(
                    self.db,
                    self.uid,
                    "How is our Shimla trip looking for me, my wife, and my daughter?",
                )
            )

        done = events[-1]
        self.assertEqual(done["kind"], "done")
        tool_names = [t["name"] for t in done["tool_trace"]]
        self.assertIn("orbit_synastry(Meera)", tool_names)
        self.assertIn("orbit_synastry(Aanya)", tool_names)
        self.assertIn("micro_pulse", tool_names)
        self.assertIn("pulse", done["visuals"])
        self.assertTrue(done["recalled_essences"])
        self.assertIn("[Recalled Conversation Essences (DB Identifier Index)]", seen_input["input"])
        sched_mock.assert_called_once()

    def test_beta_security_brief_backup_and_account_lifecycle(self):
        self.addCleanup(auth_service.RATE_LIMITER.reset)

        # 1. Health & Readiness Probes
        self.assertEqual(self.client.get("/healthz").json()["status"], "ok")
        ready = self.client.get("/readyz").json()
        self.assertEqual(ready["status"], "ready")
        self.assertTrue(ready["fts5"])

        # 2. 7-Day Brief Strip + Active Essence Radar
        analyze_exchange_sync(
            self.db,
            self.uid,
            "Planning our family trip to Shimla in 2026-12",
            "==Start early before midday==.",
            ["travel_relocation"],
            intent_tier="short_window",
            allow_llm=False,
        )
        brief = self.client.get("/api/brief").json()
        self.assertEqual(len(brief["week_strip"]), 7)
        self.assertEqual(brief["week_strip"][0]["score"], brief["daily"]["score"])
        self.assertGreaterEqual(len(brief["active_threads"]), 1)
        self.assertIn("Shimla", brief["active_threads"][0]["title"])

        # 3. Online SQLite Backup
        snap_dir = self.db.db_path.parent / "snaps"
        backup_file = self.db.create_online_backup(snap_dir / "snap1.db")
        self.assertTrue(backup_file and backup_file.exists())
        with sqlite3.connect(str(backup_file)) as bconn:
            cnt = bconn.execute("SELECT COUNT(*) FROM chat_essences WHERE user_id = ?", (self.uid,)).fetchone()[0]
            self.assertEqual(cnt, 1)

        # 4. Production Fail-Closed Guards & OTP/Chat Rate Limiting
        with patch.dict(os.environ, {"ECLIPTIQ_ENV": "production", "PANDIT_JWT_SECRET": "change-this", "SMTP_HOST": ""}):
            res_prod = self.client.post("/api/auth/request-otp", json={"email": "prod@example.invalid"})
            self.assertEqual(res_prod.status_code, 503)

        mail = {"ECLIPTIQ_ENV": "production", "PANDIT_JWT_SECRET": "x" * 32, "SMTP_HOST": "mail.example.invalid", "SMTP_USER": "u", "SMTP_PASS": "p"}
        with patch.dict(os.environ, mail), patch.object(auth_service.smtplib, "SMTP", side_effect=OSError("down")):
            failed = self.client.post("/api/auth/request-otp", json={"email": "down@example.invalid"})
            self.assertEqual(failed.status_code, 503)
            self.assertIn("could not send", failed.json()["detail"])

        with patch.dict(os.environ, {"OTP_MAX_PER_EMAIL_10M": "2"}):
            auth_service.RATE_LIMITER.reset()
            self.assertEqual(self.client.post("/api/auth/request-otp", json={"email": "rl@example.invalid"}).status_code, 200)
            self.assertEqual(self.client.post("/api/auth/request-otp", json={"email": "rl@example.invalid"}).status_code, 200)
            self.assertEqual(self.client.post("/api/auth/request-otp", json={"email": "rl@example.invalid"}).status_code, 429)

        with patch.dict(os.environ, {"CHAT_RATE_LIMIT_PER_MIN": "2"}), \
                patch.object(agent, "stream_pandit_for_user", return_value=iter([{"kind": "done", "text": "ok"}])):
            auth_service.RATE_LIMITER.reset()
            self.assertEqual(self.client.post("/api/chat/stream", json={"message": "hi"}).status_code, 200)
            self.assertEqual(self.client.post("/api/chat/stream", json={"message": "hi"}).status_code, 200)
            self.assertEqual(self.client.post("/api/chat/stream", json={"message": "hi"}).status_code, 429)

        # 5. Export My Data & Full Cascade Delete Account (leaving other_uid intact)
        analyze_exchange_sync(
            self.db,
            self.other_uid,
            "When should I buy a house in 2027?",
            "==Late 2027 is supportive==.",
            ["wealth_property"],
            intent_tier="long_term_macro",
            allow_llm=False,
        )
        exp = self.client.get("/api/me/export")
        self.assertEqual(exp.status_code, 200)
        exp_json = exp.json()
        self.assertEqual(exp_json["user"]["id"], self.uid)
        self.assertEqual(len(exp_json["chat_essences"]), 1)

        del_res = self.client.delete("/api/me")
        self.assertEqual(del_res.status_code, 200)
        self.assertIsNone(self.db.get_user(self.uid))
        self.assertEqual(self.db.list_chat_essences(self.uid), [])
        self.assertEqual(self.db.search_chat_essences(self.uid, "Shimla"), [])
        # Other user remains completely untouched
        self.assertIsNotNone(self.db.get_user(self.other_uid))
        self.assertEqual(len(self.db.list_chat_essences(self.other_uid)), 1)

    def test_launch_muhurta_horizon_moment_and_live_tool_loop(self):
        now = datetime(2026, 12, 23, 16, 0)
        with patch.object(agent, "_get_genai_client", side_effect=TimeoutError):
            # 1. 'moment' must NEVER match 'mom' (relationship_or_person)
            p_moment = agent._plan_user_query(
                "no you can do the check for next 2 or 3 months as well. I just need best time or moment",
                now,
            )
            self.assertEqual(p_moment["tier"], "long_term_macro")
            self.assertGreaterEqual(p_moment["days"], 90)
            self.assertIn("find_best_dates", [n for n, _ in p_moment["tools"]])

            # 2. 3-to-6 month Play Store Bhagya launch prompt covers full 6-month (186d) horizon + dual Varshaphala + Shadbala
            p_launch = agent._plan_user_query(
                "i think i am going to launch this application on google playstore. "
                "When in near future would be the best time and date in good bhagya mode? "
                "Check it for next 3 month or maybe 6 month to provide best possible vindow.",
                now,
            )
            self.assertEqual(p_launch["tier"], "long_term_macro")
            self.assertGreaterEqual(p_launch["days"], 180)
            tool_map = list(p_launch["tools"])
            tool_names = [n for n, _ in tool_map]
            self.assertIn("find_best_dates", tool_names)
            self.assertIn("domain_scan", tool_names)
            self.assertIn("macro_scan", tool_names)
            self.assertIn("shadbala", tool_names)
            varsh_years = [a["year"] for n, a in tool_map if n == "varshaphala"]
            self.assertEqual(varsh_years, [2026, 2027])

        # 3. Verify `find_best_dates` output spans months and ranks auspicious dates
        best_out = astro.run_user_astro_tool(
            OWNER,
            "find_best_dates",
            {"start_date": "2026-12-23", "end_date": "2027-06-23", "domain": "career"},
        )
        self.assertIn("MONTH-BY-MONTH MACRO & BHAGYA OVERVIEW", best_out)
        self.assertIn("2027-05", best_out)
        self.assertIn("TOP 10 AUSPICIOUS LAUNCH", best_out)

        # 4. Verify live multi-round function calling when LLM requests an extra window on the fly
        rounds = []

        def fake_multi_round(**kw):
            rounds.append(kw)
            if len(rounds) == 1:
                return [
                    NS(event_type="interaction.created", interaction=NS(id="inter_1")),
                    NS(
                        event_type="step.start",
                        index=0,
                        step=NS(type="function_call", id="fc_1", name="ephemeris", arguments={"date": "2027-04-10", "days": 5}),
                    ),
                    NS(event_type="interaction.completed", interaction=NS(id="inter_1", steps=[], usage=NS(total_tokens=120))),
                ]
            return [
                NS(event_type="step.delta", delta=NS(type="text", text="April 12 looks steady.")),
                NS(event_type="interaction.completed", interaction=NS(id="inter_2", steps=[], usage=NS(total_tokens=200))),
            ]

        min_plan = dict(
            tier="daily_check",
            label="Test",
            thinking="low",
            deep=False,
            themes=[],
            tools=[],
            new_person=None,
            start_date="2026-12-23",
            days=3,
        )
        with patch.object(agent, "_plan_user_query", return_value=min_plan), \
                patch.object(agent, "_get_genai_client", return_value=NS(interactions=NS(create=fake_multi_round))), \
                patch.object(agent, "schedule_async_thematic_update"):
            evs = list(agent.stream_pandit_for_user(self.db, self.uid, "Check April 10 2027"))

        self.assertEqual(len(rounds), 2)
        self.assertIn("ephemeris", [t["name"] for t in evs[-1]["tool_trace"]])
        self.assertEqual(evs[-1]["text"], "April 12 looks steady.")


if __name__ == "__main__":
    unittest.main()
