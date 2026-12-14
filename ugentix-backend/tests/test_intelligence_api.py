"""The intelligence endpoint: one report in, the whole reasoning bundle out, scoped to its owner."""
import time
import unittest

import app.routers.tests as tests_router
from tests._doubles.stub_engine import StubEngine

try:
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import runner
    HAVE_STACK = True
except ImportError:  # pragma: no cover
    HAVE_STACK = False

from unittest import mock

PW = "Secret123"


def auth(token):
    return {"Authorization": f"Bearer {token}"}


@unittest.skipUnless(HAVE_STACK, "fastapi/sqlalchemy/httpx not installed")
class IntelligenceApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._ctx = TestClient(app)
        cls.c = cls._ctx.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls._ctx.__exit__(None, None, None)

    def signup(self, email):
        r = self.c.post("/api/auth/signup", json={"full_name": "Test User", "email": email, "password": PW,
                                                  "terms_accepted": True})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["access_token"]

    def finished_report(self, email, name, *, market_research=True):
        token = self.signup(email)
        app_row = self.c.post("/api/applications", headers=auth(token),
                              json={"application_name": name, "target_url": f"https://{name.lower()}.example.com"}).json()
        agents = [{"agent_id": f"agent_{k}", "agent_type": k, "agent_settings": {}, "enabled": True}
                  for k in ("ExplorerAgent", "GoalOrientedAgent")]
        with mock.patch.object(runner, "get_engine", lambda: StubEngine()), \
                mock.patch.object(tests_router, "check_url", lambda url, allow_private=False: None):
            sub = self.c.post("/api/tests", headers=auth(token), json={
                "application_id": app_row["application_id"],
                "test_configuration": {"target_url": app_row["target_url"], "selected_agents": agents,
                                       "testing_goals": ["Find the contact page"], "simulation_settings": {},
                                       "market_research": market_research}})
            self.assertEqual(sub.status_code, 202, sub.text)
            sim_id = sub.json()["simulation_id"]
            end = time.time() + 15
            while time.time() < end:
                snap = self.c.get(f"/api/simulations/{sim_id}/live", headers=auth(token)).json()
                if snap["simulation_status"] in ("completed", "failed"):
                    break
                time.sleep(0.1)
        return token, app_row, sim_id

    def test_bundle_has_every_section(self):
        token, _, sim_id = self.finished_report("intel@example.com", "Intel")
        r = self.c.get(f"/api/reports/report_{sim_id}/intelligence", headers=auth(token))
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        for key in ("graph", "market", "plan", "next_actions", "replay", "evaluation", "provenance"):
            self.assertIn(key, body)
        self.assertEqual(body["graph"]["status"], "computed")
        self.assertEqual(body["plan"]["status"], "computed")
        self.assertTrue(body["provenance"]["missing"])

    def test_findings_are_regrouped_when_the_run_did_not_store_codes(self):
        token, _, sim_id = self.finished_report("intel2@example.com", "Intel2")
        body = self.c.get(f"/api/reports/report_{sim_id}/intelligence", headers=auth(token)).json()
        self.assertIn("regrouped", body["findings_source"])
        self.assertTrue(body["plan"]["selected"])

    def test_report_read_does_not_start_market_search_for_an_audit_only_run(self):
        token, _, sim_id = self.finished_report("intel3@example.com", "Intel3", market_research=False)
        with mock.patch("app.routers.intelligence._market") as search:
            body = self.c.get(f"/api/reports/report_{sim_id}/intelligence", headers=auth(token)).json()
        search.assert_not_called()
        self.assertEqual(body["market_request"]["status"], "not_requested")
        self.assertEqual(body["market"]["status"], "no_evidence")

    def test_another_users_report_is_not_found(self):
        token, _, sim_id = self.finished_report("intel4@example.com", "Intel4")
        other = self.signup("intel5@example.com")
        r = self.c.get(f"/api/reports/report_{sim_id}/intelligence", headers=auth(other))
        self.assertEqual(r.status_code, 404)


if __name__ == "__main__":
    unittest.main()
