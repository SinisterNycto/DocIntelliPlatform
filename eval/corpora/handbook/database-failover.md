# Database Failover Runbook

Lanternfish stores telemetry and account data in Moraine, a PostgreSQL 16 cluster with one primary and two synchronous replicas in the eu-west-3 region, plus an asynchronous disaster-recovery replica in eu-central-1. This runbook is for the database team (@db-oncall) and for incident commanders who need to understand what failover involves.

## When to fail over

Fail over to a replica when the primary has been unreachable for more than 90 seconds, or when replication lag on both synchronous replicas exceeds 30 seconds and is still growing. Do not fail over for slow queries alone; kill the offending queries first.

Automatic failover is handled by Patroni, which promotes a synchronous replica once the primary misses 3 consecutive health checks, 10 seconds apart. Manual failover is only needed if Patroni itself is unhealthy.

## Manual failover

1. Declare at least a SEV2 incident, as described in the Incident Response runbook, and post in #db-oncall that a manual failover is starting.
2. Pause writes by setting the Semaphore flag `moraine-read-only` to on. The ingestion service buffers incoming telemetry in Kafka for up to 6 hours while writes are paused.
3. Check which replica has the most recent log position with `owl-db lag --cluster moraine`.
4. Promote it with `owl-db promote --cluster moraine --node <replica>`.
5. Point the service DNS name `moraine-rw.internal` at the new primary. The record has a TTL of 30 seconds.
6. Turn `moraine-read-only` off and watch the Kafka backlog drain.

## Regional disaster recovery

Promoting the eu-central-1 replica is a last resort, because asynchronous replication can lose up to 5 minutes of data. It requires approval from the VP of Engineering and the head of the database team, Priya Raghunathan.

## Backups

Full backups run daily at 01:30 UTC and are kept for 35 days. Write-ahead logs are archived continuously, which allows point-in-time recovery to any moment within the last 7 days. Restores are tested on the first Tuesday of every month.
