"""RCA Explorer, the policy view and History's filters, against real records."""

from __future__ import annotations

import pytest

from aegis.db.models import FalsificationTest, Hypothesis, Incident, OperatorFeedback, User
from aegis.db.session import session_scope
from tests.integration.helpers import client, login, make_user

pytestmark = pytest.mark.integration


async def _seed() -> None:
    async with session_scope() as s:
        a = Incident(
            key="INC-0001",
            title="pool",
            status="resolved",
            severity="sev2",
            service="inventory",
            mode="demo",
            fingerprint="a",
            fault_class="db_pool_exhaustion",
        )
        b = Incident(
            key="INC-0002",
            title="errors",
            status="escalated",
            severity="sev3",
            service="orders",
            mode="demo",
            fingerprint="b",
        )
        s.add_all([a, b])
        await s.flush()
        h1 = Hypothesis(
            incident_id=a.id,
            label="H1",
            title="Pool exhaustion",
            statement="s",
            fault_class="db_pool_exhaustion",
            component="inventory",
            prior=0.6,
            confidence=0.9,
            status="survived",
        )
        h2 = Hypothesis(
            incident_id=a.id,
            label="H2",
            title="CPU",
            statement="s",
            fault_class="cpu_saturation",
            component="inventory",
            prior=0.2,
            confidence=0.0,
            status="refuted",
        )
        h3 = Hypothesis(
            incident_id=b.id,
            label="H1",
            title="Error burst",
            statement="s",
            fault_class="error_burst",
            component="orders",
            prior=0.7,
            confidence=0.7,
            status="inconclusive",
        )
        s.add_all([h1, h2, h3])
        await s.flush()
        a.root_cause_hypothesis_id = h1.id
        s.add_all(
            [
                FalsificationTest(
                    hypothesis_id=h1.id, template="origin_first", rationale="r", outcome="survived"
                ),
                FalsificationTest(
                    hypothesis_id=h1.id, template="direct_signal_degraded", rationale="r", outcome="survived"
                ),
                FalsificationTest(
                    hypothesis_id=h2.id, template="direct_signal_degraded", rationale="r", outcome="refuted"
                ),
            ]
        )
        uid = (await s.execute(User.__table__.select().limit(1))).first()
        if uid:
            s.add(
                OperatorFeedback(
                    incident_id=a.id,
                    user_id=uid.id,
                    verdict="confirm_root_cause",
                    target_type="incident",
                    reason="confirmed",
                )
            )


async def test_rca_explorer(db: None) -> None:
    await make_user("vic", "viewer")
    await _seed()
    async with client() as c:
        h = await login(c, "vic")
        rows = (await c.get("/api/v1/rca/hypotheses", headers=h)).json()
        assert {(r["incident"], r["label"], r["status"]) for r in rows} == {
            ("INC-0001", "H1", "survived"),
            ("INC-0001", "H2", "refuted"),
            ("INC-0002", "H1", "inconclusive"),
        }
        roots = (await c.get("/api/v1/rca/hypotheses?root_cause_only=true", headers=h)).json()
        assert [(r["incident"], r["label"], len(r["tests"])) for r in roots] == [("INC-0001", "H1", 2)]
        refuted = (await c.get("/api/v1/rca/hypotheses?status=refuted", headers=h)).json()
        assert [r["fault_class"] for r in refuted] == ["cpu_saturation"]
        s = (await c.get("/api/v1/rca/summary", headers=h)).json()
        assert s["hypotheses"] == 3 and s["incidents"] == 2
        pool = next(f for f in s["faults"] if f["fault_class"] == "db_pool_exhaustion")
        assert pool["named_root_cause"] == 1 and pool["by_status"] == {"survived": 1}
        assert pool["operator"] == {"confirm_root_cause": 1}
        dsd = next(t for t in s["tests"] if t["template"] == "direct_signal_degraded")
        assert dsd["runs"] == 2 and dsd["by_outcome"] == {"survived": 1, "refuted": 1}


async def test_history_filters_and_policies(db: None) -> None:
    await make_user("vic", "viewer")
    await _seed()
    async with client() as c:
        h = await login(c, "vic")
        closed = (
            await c.get("/api/v1/incidents?state=closed&fault_class=db_pool_exhaustion", headers=h)
        ).json()
        assert [i["key"] for i in closed["items"]] == ["INC-0001"]
        p = (await c.get("/api/v1/policies", headers=h)).json()
        tiers = {a["name"]: (a["tier"], a["required_role"]) for a in p["actions"]}
        assert tiers["rollout_restart"] == ("MEDIUM", "approver")
        assert tiers["rollback_deployment"] == ("HIGH", "admin")
        assert tiers["collect_diagnostics"] == ("LOW", "responder")
        scale = next(a for a in p["actions"] if a["name"] == "scale_replicas")
        assert scale["params_schema"]["properties"]["replicas"]["maximum"] == 10
        assert "psp-sim" not in p["services"] and p["approval_ttl_minutes"] == 15
        assert (await c.get("/api/v1/policies")).status_code == 401


async def test_admin_user_list_shows_last_sign_in(db: None) -> None:
    await make_user("ada", "admin")
    await make_user("vic", "viewer")
    async with client() as c:
        h = await login(c, "ada")
        users = {u["username"]: u for u in (await c.get("/api/v1/users", headers=h)).json()}
        assert users["ada"]["last_login_at"] and users["vic"]["last_login_at"] is None
        assert (await c.get("/api/v1/users", headers=await login(c, "vic"))).status_code == 403
