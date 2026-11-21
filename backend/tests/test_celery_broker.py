"""The worker must be able to talk to a real Redis broker.

Every other test fakes task enqueueing, so a broken celery/kombu/redis-py combination
(which crashes the worker at startup) would otherwise pass the whole suite.
"""

from app.tasks.celery_app import celery_app


def test_worker_can_publish_and_consume_through_redis(redis_url):
    with celery_app.connection_for_write(redis_url) as conn:
        conn.ensure_connection(max_retries=1)
        queue = conn.SimpleQueue("broker-smoke-test")
        try:
            queue.put({"ping": 1})
            message = queue.get(timeout=5)
            message.ack()
            assert message.payload == {"ping": 1}
        finally:
            queue.clear()
            queue.close()
