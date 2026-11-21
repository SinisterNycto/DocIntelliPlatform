# Deploy Runbook

All production changes to Lanternfish go out through Perch, our deployment tool. This runbook covers normal deploys, the deploy freeze, and rollbacks.

## Normal deploys

1. Merge your pull request into `main` after at least one approving review. Changes to the billing service need two approvals, one of them from the payments team.
2. Perch builds the image and deploys it to staging automatically. Wait until the staging smoke suite passes; it usually takes about 8 minutes.
3. Promote to production with `perch promote <service> --to prod`. Perch rolls out to 10 percent of pods first and watches the error rate for 15 minutes.
4. If the canary's error rate stays below 0.5 percent, Perch completes the rollout automatically. Otherwise it halts and rolls the canary back.

Deploy windows are Monday to Thursday, 09:00 to 17:00 Lisbon time. Friday deploys need approval from the engineering manager on duty, and are never allowed after 13:00.

## Deploy freeze

There is a company-wide deploy freeze from 20 December to 3 January every year, and during the 48 hours before any scheduled major customer migration.

During a freeze, only fixes for active SEV1 or SEV2 incidents may be deployed. They need approval from the incident commander and a second engineer, recorded in the incident channel.

## Database migrations

Schema migrations run as a separate Perch job with `perch migrate <service>`. Migrations must be backwards compatible with the previous release, so that a rollback never needs a schema rollback. Any migration expected to lock a table for more than 2 seconds must be reviewed by the database team first.

## Rollbacks

Roll back with `perch rollback <service>`, which redeploys the previous image within about 3 minutes. Perch keeps the last 20 images per service.

Roll back first and investigate afterwards whenever a deploy correlates with a SEV1 or SEV2. A rollback during an incident does not need extra approval, even during a freeze or outside deploy windows.

## Feature flags

Risky changes should ship behind a flag in Semaphore, our flag service. Flags older than 90 days are reported weekly to their owners, and must be removed or justified.
