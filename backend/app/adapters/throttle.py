"""A per-host pace shared by every worker process: one request per interval to one host.

A caller takes the host's token with `SET polite:{host} 1 NX PX <interval>`; while the token
exists it sleeps until it expires (at most a second at a time) and tries again.
"""

import time

import redis

from app.ports import TransientError

_POLL_S = 1.0


class RedisHostThrottle:
    def __init__(self, redis_url: str, max_wait_s: float = 120):
        self.max_wait_s = max_wait_s
        self._redis = redis.Redis.from_url(redis_url, socket_timeout=5, socket_connect_timeout=5)

    def wait(self, host: str, interval_s: float) -> None:
        key = f"polite:{host}"
        interval_ms = max(1, int(interval_s * 1000))
        deadline = time.monotonic() + self.max_wait_s
        while True:
            try:
                if self._redis.set(key, 1, nx=True, px=interval_ms):
                    return
                left_ms = self._redis.pttl(key)
            except redis.RedisError as exc:
                raise TransientError(f"throttle unavailable: {exc}") from exc
            pause = min(left_ms / 1000, _POLL_S) if left_ms > 0 else 0.02
            if time.monotonic() + pause > deadline:
                raise TransientError(f"waited too long for a turn to fetch from {host}")
            time.sleep(pause)
