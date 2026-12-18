from __future__ import annotations

import asyncio
import hashlib
import json

from synapse_server.redis_runtime import RedisEventBus, RedisSlidingWindowLimiter


class FakeRedis:
    def __init__(self, result=1):
        self.result = result
        self.calls = []
        self.published = []

    async def eval(self, *args):
        self.calls.append(args)
        return self.result

    async def ping(self):
        return True

    async def publish(self, channel, payload):
        self.published.append((channel, payload))
        return 1


def test_redis_rate_limit_uses_server_clock_inside_atomic_script():
    client = FakeRedis(1)
    limiter = RedisSlidingWindowLimiter(client)
    allowed = asyncio.run(limiter.check("session:player-secret", 15, 60))
    assert allowed is True
    args = client.calls[0]
    assert args[1] == 1
    assert args[2].startswith("synapse:ratelimit:v1:")
    assert args[2].endswith(hashlib.sha256(b"session:player-secret").hexdigest())
    assert args[3:5] == (60_000, 15)
    assert "redis.call('TIME')" in args[0]
    assert "time.time" not in args[0]
    assert len(args[5]) == 32
    assert "session:player-secret" not in args[2]


def test_redis_rate_limit_clamps_invalid_limits_and_fails_closed():
    client = FakeRedis(0)
    limiter = RedisSlidingWindowLimiter(client)
    assert asyncio.run(limiter.check("key", 0, 0)) is False
    assert client.calls[0][3:5] == (1000, 1)


def test_redis_event_bus_publishes_only_public_invalidation_fields():
    client = FakeRedis()
    bus = RedisEventBus("redis://unused", client=client)
    asyncio.run(bus.publish_state("session-123"))
    asyncio.run(bus.publish_disconnect("session-123", "player-456"))
    events = [json.loads(payload) for _, payload in client.published]
    assert events == [
        {"type": "STATE", "session_id": "session-123"},
        {"type": "DISCONNECT", "session_id": "session-123", "player_id": "player-456"},
    ]
    assert all("token" not in str(event).lower() and "private" not in str(event).lower() for event in events)
