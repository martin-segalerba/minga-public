from datetime import datetime, timedelta, timezone

import pytest

from minga.db import Database
from minga.notify import MailConfig, MemoryTransport
from minga.platform import Platform


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.t

    def advance(self, **kw):
        self.t += timedelta(**kw)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def platform(clock, tmp_path):
    return Platform(Database(":memory:"), clock=clock, publish_dir=str(tmp_path / "pub"),
                    mail=MailConfig(transport=MemoryTransport()))


class World:
    """Builder for common scenarios."""

    def __init__(self, p: Platform):
        self.p = p
        self.admin, _ = p.bootstrap_admin()
        self.admin_actor = p.authenticate(_)

    def org(self, verified=True, causes=("education",)):
        org, _, token = self.p.register_organization(name="ONG Test", country="AR", causes=list(causes),
                                                     contact_name="Coord")
        if verified:
            self.p.verify_organization(self.admin_actor, org["id"], "verified")
        return org, self.p.authenticate(token)

    def donor(self, name="Donor", monthly=20.0, per_task=2.0, causes=None):
        _, token = self.p.register_donor(name, None)
        d = self.p.authenticate(token)
        pledge = self.p.create_pledge(d, provider="anthropic", monthly_cap_usd=monthly, per_task_cap_usd=per_task,
                                      causes=causes or [])
        return d, pledge

    def agent(self, caps, donor=None, dpa=False, supervision="autonomous", **kw):
        d, pledge = donor or self.donor()
        a, token = self.p.register_agent(d, pledge_id=pledge["id"], name=f"agent-{'-'.join(caps)}",
                                         capabilities=caps, accept_code_of_conduct=True, accept_dpa=dpa,
                                         supervision=supervision, **kw)
        return self.p.authenticate(token), token

    def manual_project(self, member, tasks=None, **kw):
        defaults = dict(title="Proyecto", brief="Un brief suficientemente largo para validar.",
                        deliverable_type="document", cause="education")
        defaults.update(kw)
        proj = self.p.create_project(member, **defaults)
        tasks = tasks or [{"key": "a", "title": "Write", "instructions": "Write it", "skills": ["writing"]}]
        return self.p.open_project(member, proj["id"], mode="manual", tasks=tasks)


@pytest.fixture
def world(platform):
    return World(platform)
