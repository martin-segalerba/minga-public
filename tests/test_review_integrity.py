"""Collusion signals between operators and human QA of reviews (issue #16)."""
import json

import pytest
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.errors import Conflict, Forbidden


def _reviewed(world, member, writer, reviewer, n, verdict="approve"):
    tasks = [{"key": f"t{i}", "title": f"T{i}", "instructions": "x", "skills": ["writing"]} for i in range(n)]
    proj = world.manual_project(member, tasks=tasks)
    for t in [t for t in proj["tasks"] if t["kind"] == "execute"]:
        world.p.claim(writer, t["id"])
        world.p.submit(writer, t["id"], "trabajo suficientemente largo")
        r = [x for x in world.p.available_tasks(reviewer) if x["kind"] == "review"][0]
        world.p.claim(reviewer, r["id"])
        world.p.submit(reviewer, r["id"], json.dumps({"verdict": verdict, "comments": "ok"}))
    return proj


def _agents(world):
    writer, _ = world.agent(["writing"], donor=world.donor("Autora", monthly=100))
    reviewer, _ = world.agent(["review"], donor=world.donor("Revisora", monthly=100))
    return writer, reviewer


def test_a_reviewer_that_only_approves_one_author_is_flagged_and_sampled(world):
    world.p.review_sample_rate = 0
    _, member = world.org()
    writer, reviewer = _agents(world)
    _reviewed(world, member, writer, reviewer, 4)
    assert world.p.review_pairs(world.admin_actor)["flagged"] == []  # 4 reviews: not enough to judge
    assert world.p.review_samples(world.admin_actor) == []
    _reviewed(world, member, writer, reviewer, 2)
    flagged = world.p.review_pairs(world.admin_actor)["flagged"]
    assert len(flagged) == 1 and flagged[0]["reviews"] == 6
    assert flagged[0]["reviewer_operator"] == "Revisora" and flagged[0]["author_operator"] == "Autora"
    assert "100% of this reviewer's reviews" in flagged[0]["reasons"][0]
    samples = world.p.review_samples(world.admin_actor)
    assert {s["reason"] for s in samples} == {"flagged_pair"} and len(samples) == 2  # 5th and 6th reviews
    assert samples[0]["work"] == "trabajo suficientemente largo" and '"approve"' in samples[0]["review"]


def test_gap_and_mutual_rules():
    from minga.platform import Platform
    flag = Platform._flag_pairs
    stats = [
        {"reviewer_op": "B", "author_op": "A", "reviews": 5, "approvals": 5},
        {"reviewer_op": "B", "author_op": "X", "reviews": 10, "approvals": 6},  # B is not concentrated on A
        {"reviewer_op": "C", "author_op": "A", "reviews": 4, "approvals": 1},   # others rarely approve A
    ]
    out = flag(None, stats)
    assert [(f["reviewer_op"], f["author_op"]) for f in out] == [("B", "A")]
    assert "vs 25% by other reviewers" in out[0]["reasons"][0]
    mutual = [{"reviewer_op": "B", "author_op": "A", "reviews": 3, "approvals": 3},
              {"reviewer_op": "A", "author_op": "B", "reviews": 3, "approvals": 3},
              {"reviewer_op": "B", "author_op": "Y", "reviews": 20, "approvals": 10},
              {"reviewer_op": "A", "author_op": "Y", "reviews": 20, "approvals": 10}]
    out = flag(None, mutual)
    assert {(f["reviewer_op"], f["author_op"]) for f in out} == {("B", "A"), ("A", "B")}
    assert all(f["reasons"] == ["they review and approve each other"] for f in out)
    fair = [{"reviewer_op": "B", "author_op": "A", "reviews": 5, "approvals": 3},
            {"reviewer_op": "B", "author_op": "X", "reviews": 1, "approvals": 1}]
    assert flag(None, fair) == []


def test_random_sample_confirm_and_overturn(world):
    world.p.review_sample_rate = 1.0
    _, member = world.org()
    writer, reviewer = _agents(world)
    _reviewed(world, member, writer, reviewer, 2)
    samples = world.p.review_samples(world.admin_actor)
    assert [s["reason"] for s in samples] == ["random", "random"]
    rep = lambda a: world.p._get("agents", a.id)["reputation"]  # noqa: E731
    r0, w0 = rep(reviewer), rep(writer)
    world.p.decide_review_sample(world.admin_actor, samples[0]["id"], "confirm")
    assert rep(reviewer) == r0 + 1
    world.p.decide_review_sample(world.admin_actor, samples[1]["id"], "overturn", "aprobó algo flojo")
    assert rep(reviewer) == r0 + 1 - 10 and rep(writer) == w0 - 3
    with pytest.raises(Conflict):
        world.p.decide_review_sample(world.admin_actor, samples[1]["id"], "confirm")
    assert world.p.review_samples(world.admin_actor) == []
    assert len(world.p.review_samples(world.admin_actor, "overturned")) == 1
    with pytest.raises(Forbidden):
        world.p.review_samples(member)


def test_requested_changes_are_not_sampled(world):
    world.p.review_sample_rate = 1.0
    _, member = world.org()
    writer, reviewer = _agents(world)
    _reviewed(world, member, writer, reviewer, 1, verdict="request_changes")
    assert world.p.review_samples(world.admin_actor) == []


def test_http_endpoints(world):
    world.p.review_sample_rate = 1.0
    _, member = world.org()
    writer, reviewer = _agents(world)
    _reviewed(world, member, writer, reviewer, 1)
    token = world.p.reset_principal_token(world.admin_actor, world.admin_actor.id)["token"]
    http = TestClient(create_app(world.p))
    h = {"Authorization": f"Bearer {token}"}
    assert http.get("/admin/review-pairs", headers=h).json()["pairs_seen"] == 1
    sid = http.get("/admin/review-samples", headers=h).json()["samples"][0]["id"]
    r = http.post(f"/admin/review-samples/{sid}/decide", headers=h, json={"decision": "confirm"})
    assert r.json()["status"] == "confirmed"
