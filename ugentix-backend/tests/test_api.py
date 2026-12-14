"""End-to-end API tests (need fastapi + sqlalchemy + httpx installed: pip install -r requirements.txt)."""
import time
import unittest
from contextlib import contextmanager
from unittest import mock

import app.routers.tests as tests_router
from tests._doubles.stub_engine import StubEngine

try:
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import runner
    HAVE_STACK = True
except ImportError:  # pragma: no cover
    HAVE_STACK = False

PW = "Secret123"


def auth(token): return {"Authorization": f"Bearer {token}"}


@contextmanager
def api_plumbing():
    """Run a submission through the API's plumbing with a test double engine.

    These tests check the API (submit, poll, report, notifications, permissions), so no browser is started and the
    target host is not resolved: the DNS check is patched out for the same reason. The product itself has no such
    switch - ENGINE_MODE can only be "real".
    """
    with mock.patch.object(runner, "get_engine", lambda: StubEngine()), \
            mock.patch.object(tests_router, "check_url", lambda url, allow_private=False: None):
        yield


@unittest.skipUnless(HAVE_STACK, "fastapi/sqlalchemy/httpx not installed")
class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._ctx = TestClient(app)
        cls.c = cls._ctx.__enter__()  # runs the lifespan (creates tables)

    @classmethod
    def tearDownClass(cls):
        cls._ctx.__exit__(None, None, None)

    def signup(self, email):
        r = self.c.post("/api/auth/signup", json={"full_name": "Test User", "email": email, "password": PW, "terms_accepted": True})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["access_token"]

    def wait_done(self, token, sim_id, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            snap = self.c.get(f"/api/simulations/{sim_id}/live", headers=auth(token)).json()
            if snap["simulation_status"] in ("completed", "failed"):
                return snap
            time.sleep(0.1)
        self.fail("simulation did not finish")

    def test_auth_flow_and_errors(self):
        self.signup("a@example.com")
        dup = self.c.post("/api/auth/signup", json={"full_name": "X Y", "email": "a@example.com", "password": PW, "terms_accepted": True})
        self.assertEqual((dup.status_code, dup.json()["error_code"]), (409, "email_taken"))
        bad = self.c.post("/api/auth/login", json={"email": "a@example.com", "password": "Wrong123"})
        self.assertEqual((bad.status_code, bad.json()["error_code"]), (401, "invalid_credentials"))
        ok = self.c.post("/api/auth/login", json={"email": "A@Example.com", "password": PW, "remember_me": True})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["user"], {"full_name": "Test User", "email": "a@example.com"})
        weak = self.c.post("/api/auth/signup", json={"full_name": "X Y", "email": "w@example.com", "password": "short", "terms_accepted": True})
        self.assertEqual((weak.status_code, weak.json()["error_code"]), (422, "validation_error"))
        self.assertEqual(self.c.get("/api/applications").status_code, 401)

    def test_password_reset(self):
        self.signup("reset@example.com")
        # Patch the setting directly: it must not depend on .env or on import order.
        from dataclasses import replace
        from unittest import mock
        import app.routers.auth as auth_mod
        with mock.patch.object(auth_mod, "settings", replace(auth_mod.settings, expose_reset_token=True)):
            r = self.c.post("/api/auth/forgot-password", json={"email": "reset@example.com"}).json()
        tok = r["reset_token"]
        self.assertEqual(self.c.post("/api/auth/reset-password", json={"reset_token": tok, "new_password": "NewSecret1"}).status_code, 200)
        again = self.c.post("/api/auth/reset-password", json={"reset_token": tok, "new_password": "NewSecret2"})
        self.assertEqual((again.status_code, again.json()["error_code"]), (400, "invalid_or_expired_token"))
        self.assertEqual(self.c.post("/api/auth/login", json={"email": "reset@example.com", "password": "NewSecret1"}).status_code, 200)
        with mock.patch.object(auth_mod, "settings", replace(auth_mod.settings, expose_reset_token=True)):
            unknown = self.c.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
        self.assertEqual(unknown.status_code, 200)  # same answer, no account discovery
        self.assertNotIn("reset_token", unknown.json())

    def test_application_crud_and_isolation(self):
        t1, t2 = self.signup("o1@example.com"), self.signup("o2@example.com")
        created = self.c.post("/api/applications", headers=auth(t1), json={"application_name": "Shop", "target_url": "https://shop.example.com", "description": "demo"})
        self.assertEqual(created.status_code, 201)
        app_ = created.json()
        self.assertEqual((app_["status"], app_["simulation_count"], app_["last_tested_at"]), ("not_tested", 0, None))
        bad = self.c.post("/api/applications", headers=auth(t1), json={"application_name": "Bad", "target_url": "ftp://x"})
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(self.c.get(f"/api/applications/{app_['application_id']}", headers=auth(t2)).status_code, 404)
        self.assertEqual(self.c.get("/api/applications", headers=auth(t2)).json(), [])
        upd = self.c.put(f"/api/applications/{app_['application_id']}", headers=auth(t1),
                         json={"application_name": "Shop 2", "target_url": "https://shop.example.com", "description": ""})
        self.assertEqual(upd.json()["application_name"], "Shop 2")
        self.assertEqual(self.c.delete(f"/api/applications/{app_['application_id']}", headers=auth(t1)).status_code, 204)
        self.assertEqual(self.c.get(f"/api/applications/{app_['application_id']}", headers=auth(t1)).status_code, 404)

    def test_full_simulation_flow(self):
        """The API's whole lifecycle, driven by a test double engine: no browser, and no demo mode in the product."""
        t = self.signup("flow@example.com")
        app_ = self.c.post("/api/applications", headers=auth(t), json={"application_name": "Flow", "target_url": "https://flow.example.com"}).json()
        agents = [{"agent_id": f"agent_{k}", "agent_type": k, "agent_settings": {}, "enabled": True}
                  for k in ("ExplorerAgent", "GoalOrientedAgent")]
        with api_plumbing():
            # The market pass is a network stage; this test drives the API's plumbing, so it is switched off here
            # rather than left to reach for live sources and decide the test's runtime.
            sub = self.c.post("/api/tests", headers=auth(t), json={"application_id": app_["application_id"], "test_configuration": {
                "target_url": "https://flow.example.com", "selected_agents": agents, "testing_goals": ["Find the contact page"],
                "simulation_settings": {}, "market_research": False}})
            self.assertEqual(sub.status_code, 202, sub.text)
            body = sub.json()
            self.assertEqual((body["submission_status"], body["simulation_started"]), ("accepted", True))
            sim_id = body["simulation_id"]
            snap = self.wait_done(t, sim_id)
        self.assertEqual(snap["simulation_status"], "completed")
        self.assertEqual(snap["step_count"], 4)

        det = self.c.get(f"/api/simulations/{sim_id}", headers=auth(t)).json()
        self.assertEqual(det["engine_mode"], "real")
        self.assertEqual(det["test_configuration"]["test_id"], body["test_id"])
        self.assertEqual(len(det["actions"]), 4)
        self.assertTrue(det["issues"])
        self.assertEqual(det["issue_count"], len(det["issues"]))
        self.assertTrue(all(v == "finished" for v in det["agent_run_status"].values()))

        rep = self.c.get(f"/api/reports/report_{sim_id}", headers=auth(t)).json()
        self.assertEqual(rep["test_id"], body["test_id"])
        self.assertEqual(len(rep["detected_issues"]), det["issue_count"])
        self.assertEqual(len(self.c.get("/api/reports", headers=auth(t)).json()), 1)

        issues = self.c.get("/api/issues", headers=auth(t)).json()
        detail = self.c.get(f"/api/issues/{issues[0]['issue_id']}", headers=auth(t)).json()
        self.assertEqual(detail["application_name"], "Flow")
        self.assertIsNone(detail["recommendation"])  # API test double has no browser evidence or agent-written fix

        dash = self.c.get("/api/dashboard", headers=auth(t)).json()
        self.assertEqual((dash["total_applications"], dash["total_simulations"], dash["completed_tests"]), (1, 1, 1))
        self.assertEqual(dash["detected_issues"], det["issue_count"])
        stats = self.c.get(f"/api/applications/{app_['application_id']}/stats", headers=auth(t)).json()
        self.assertEqual(stats["completed_simulations"], 1)
        self.assertEqual(self.c.get("/api/applications", headers=auth(t)).json()[0]["status"], "tested")
        self.assertEqual(len(self.c.get("/api/analytics/simulations", headers=auth(t)).json()), 1)

        notes = self.c.get("/api/account/notifications", headers=auth(t)).json()
        kinds = {n["notification_type"] for n in notes}
        self.assertTrue({"simulation_completed", "new_report_available", "new_issue_detected"} <= kinds)
        self.assertEqual(self.c.post("/api/account/notifications/read-all", headers=auth(t)).status_code, 204)
        self.assertTrue(all(n["is_read"] for n in self.c.get("/api/account/notifications", headers=auth(t)).json()))

        other = self.signup("intruder@example.com")
        self.assertEqual(self.c.get(f"/api/simulations/{sim_id}", headers=auth(other)).status_code, 404)
        self.assertEqual(self.c.get(f"/api/reports/report_{sim_id}", headers=auth(other)).status_code, 404)
        self.assertEqual(self.c.post(f"/api/simulations/{sim_id}/stop", headers=auth(t)).json()["error_code"], "not_running")

    def test_notification_preferences_are_respected(self):
        t = self.signup("prefs@example.com")
        off = {"simulation_completed": False, "simulation_failed": True, "new_report_available": False, "new_issue_detected": False}
        self.assertEqual(self.c.put("/api/account/settings", headers=auth(t), json={"language": "ar", "notification_preferences": off}).json()["language"], "ar")
        app_ = self.c.post("/api/applications", headers=auth(t), json={"application_name": "Prefs", "target_url": "https://p.example.com"}).json()
        with api_plumbing():
            sub = self.c.post("/api/tests", headers=auth(t), json={"application_id": app_["application_id"], "test_configuration": {
                "market_research": False, "target_url": "https://p.example.com", "selected_agents": [{"agent_id": "agent_x", "agent_type": "ExplorerAgent"}], "testing_goals": ["g"]}}).json()
            self.wait_done(t, sub["simulation_id"])
        self.assertEqual(self.c.get("/api/account/notifications", headers=auth(t)).json(), [])

    def test_submit_validation(self):
        t = self.signup("val@example.com")
        app_ = self.c.post("/api/applications", headers=auth(t), json={"application_name": "Val", "target_url": "https://v.example.com"}).json()
        r = self.c.post("/api/tests", headers=auth(t), json={"application_id": app_["application_id"], "test_configuration": {
            "target_url": "https://v.example.com", "selected_agents": [], "testing_goals": []}})
        self.assertEqual(r.status_code, 422)
        r = self.c.post("/api/tests", headers=auth(t), json={"application_id": "app_missing", "test_configuration": {
            "target_url": "https://v.example.com", "selected_agents": [{"agent_id": "a", "agent_type": "ExplorerAgent"}]}})
        self.assertEqual(r.status_code, 404)

    def test_profile_and_password(self):
        t = self.signup("prof@example.com")
        self.assertEqual(self.c.put("/api/account/profile", headers=auth(t), json={"full_name": "New Name", "email": "prof2@example.com"}).json()["email"], "prof2@example.com")
        self.assertEqual(self.c.post("/api/account/change-password", headers=auth(t), json={"current_password": "nope12345", "new_password": "Another123"}).status_code, 400)
        self.assertEqual(self.c.post("/api/account/change-password", headers=auth(t), json={"current_password": PW, "new_password": "Another123"}).status_code, 204)
        self.assertEqual(self.c.post("/api/auth/login", json={"email": "prof2@example.com", "password": "Another123"}).status_code, 200)

    def test_health(self):
        self.assertEqual(self.c.get("/api/health").json()["status"], "ok")


if __name__ == "__main__":
    unittest.main()
