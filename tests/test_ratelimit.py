"""Rate limiter backends (#10). Redis is exercised through a fake client
that implements the commands the adapter uses, so CI needs no Redis."""
import pytest
from fastapi.testclient import TestClient

from minga import ratelimit
from minga.ratelimit import MemoryLimiter, RedisLimiter, limiter_from_env, limiter_key


class FakeRedis:
    """Sorted sets with the subset of commands RedisLimiter sends, shared by
    every limiter that uses the same instance (like processes sharing Redis)."""

    def __init__(self, fail=False):
        self.z: dict[str, dict[str, float]] = {}
        self.ttl: dict[str, int] = {}
        self.fail = fail

    def pipeline(self, transaction=True):
        assert transaction, "the window must be updated atomically"
        return FakePipe(self)


class FakePipe:
    def __init__(self, r):
        self.r, self.ops = r, []

    def zremrangebyscore(self, k, lo, hi):
        self.ops.append(("zrem", k, lo, hi))

    def zadd(self, k, mapping):
        self.ops.append(("zadd", k, mapping))

    def zcard(self, k):
        self.ops.append(("zcard", k))

    def expire(self, k, s):
        self.ops.append(("expire", k, s))

    def execute(self):
        if self.r.fail:
            raise ConnectionError("redis down")
        out = []
        for op in self.ops:
            z = self.r.z.setdefault(op[1], {})
            if op[0] == "zrem":
                for m in [m for m, s in z.items() if op[2] <= s <= op[3]]:
                    del z[m]
                out.append(None)
            elif op[0] == "zadd":
                z.update(op[2]); out.append(len(op[2]))
            elif op[0] == "zcard":
                out.append(len(z))
            else:
                self.r.ttl[op[1]] = op[2]; out.append(True)
        return out


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.mark.parametrize("make", [
    lambda clock: MemoryLimiter(3, clock=clock),
    lambda clock: RedisLimiter(FakeRedis(), 3, clock=clock),
])
def test_window_blocks_then_frees(make):
    clock = Clock()
    lim = make(clock)
    assert [lim.hit("a") for _ in range(4)] == [True, True, True, False]
    assert lim.hit("b"), "keys are independent"
    clock.t += 61
    assert lim.hit("a"), "the window slides"


def test_redis_shared_between_processes_and_expires():
    r, clock = FakeRedis(), Clock()
    p1, p2 = RedisLimiter(r, 2, clock=clock), RedisLimiter(r, 2, clock=clock)
    assert p1.hit("k") and p2.hit("k")
    assert not p1.hit("k") and not p2.hit("k")
    assert r.ttl["minga:rl:k"] == 61, "idle keys expire on their own"


def test_redis_down_lets_requests_through(caplog):
    lim = RedisLimiter(FakeRedis(fail=True), 1)
    assert lim.hit("k") and lim.hit("k")
    assert "Redis unavailable" in caplog.text


def test_key_never_contains_the_token():
    token = "agt_" + "x" * 40
    key = limiter_key(token)
    assert token[:8] not in key and len(key) == 32
    assert key == limiter_key(token) != limiter_key(token + "y")


def test_from_env(monkeypatch):
    monkeypatch.delenv("MINGA_REDIS_URL", raising=False)
    assert isinstance(limiter_from_env(5), MemoryLimiter)
    monkeypatch.setenv("MINGA_REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setitem(__import__("sys").modules, "redis", None)  # simulate not installed
    with pytest.raises(RuntimeError, match="redis"):
        limiter_from_env(5)


def test_api_returns_429_with_injected_limiter(tmp_path):
    from minga.api import create_app
    from minga.platform import Platform
    from minga.db import Database

    plat = Platform(Database(str(tmp_path / "m.db")), publish_dir=str(tmp_path / "pub"))
    lim = RedisLimiter(FakeRedis(), 2)
    client = TestClient(create_app(plat, limiter=lim))
    h = {"Authorization": "Bearer agt_nope"}
    codes = [client.get("/me", headers=h).status_code for _ in range(3)]
    assert codes[:2] != [429, 429] and codes[2] == 429
    assert ratelimit.WINDOW_SECONDS == 60
