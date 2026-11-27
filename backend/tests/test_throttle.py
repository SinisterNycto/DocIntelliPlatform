"""The Redis per-host throttle against a real Redis."""

import time
import uuid

import pytest

from app.adapters.throttle import RedisHostThrottle
from app.ports import TransientError


def host() -> str:
    return f"{uuid.uuid4().hex}.example.com"


def test_second_wait_blocks_for_interval(redis_url):
    throttle = RedisHostThrottle(redis_url)
    name = host()

    first = time.monotonic()
    throttle.wait(name, 0.4)
    throttle.wait(name, 0.4)
    elapsed = time.monotonic() - first

    assert 0.35 <= elapsed < 3


def test_other_hosts_do_not_wait_for_each_other(redis_url):
    throttle = RedisHostThrottle(redis_url)

    start = time.monotonic()
    throttle.wait(host(), 5)
    throttle.wait(host(), 5)

    assert time.monotonic() - start < 1


def test_wait_gives_up_with_transient_error(redis_url):
    throttle = RedisHostThrottle(redis_url, max_wait_s=0.3)
    name = host()
    throttle.wait(name, 30)

    start = time.monotonic()
    with pytest.raises(TransientError):
        throttle.wait(name, 30)

    assert time.monotonic() - start < 2


def test_unreachable_redis_is_transient():
    throttle = RedisHostThrottle("redis://127.0.0.1:1/0")

    with pytest.raises(TransientError):
        throttle.wait(host(), 1)
