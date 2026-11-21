# Incident Response Runbook

This runbook describes how Pellucid Owl Systems handles production incidents on Lanternfish, from the first page to the postmortem. Paging rules and response times are in the On-Call Policy.

## Severity levels

- SEV1: customers cannot receive container temperature alerts, data loss is possible, or a security breach is suspected.
- SEV2: degraded service, such as alerts delayed by more than 10 minutes, the dashboard unavailable, or one region affected.
- SEV3: an internal problem with no customer impact yet, such as a failing nightly job or a single replica down.

When in doubt, declare the higher severity. Downgrading later is cheap; under-reacting is not.

## Declaring an incident

1. Acknowledge the page in Hootline.
2. In Slack, run `/owl incident start` with a one-line summary. This creates a channel named after the incident number, for example #inc-0412, and opens the Zoom incident bridge.
3. Assign the three roles: incident commander, communications lead and scribe. On a small incident one person may hold more than one role, but for a SEV1 the incident commander must not also be the person fixing the problem.

## Roles

The incident commander coordinates the response, decides on mitigations and calls the incident resolved. They do not need to be the most senior engineer present.

The communications lead posts status updates. For SEV1 incidents, the first public update on status.lanternfish.io must go out within 20 minutes of declaring the incident, then every 30 minutes until resolution. For SEV2, updates are posted every 60 minutes.

The scribe keeps a timeline in the incident channel: what was observed, what was tried and when.

## Escalation

Pull in the database team through the @db-oncall handle if the problem involves the Moraine cluster; the Database Failover runbook describes what they will do. For suspected security breaches, page the security lead, Tobias Arendt, directly in Hootline and stop any discussion of the details in public channels.

If a SEV1 is not mitigated within 60 minutes, the incident commander must inform the VP of Engineering, Mireille Okonkwo-Hale.

## Resolution and postmortems

An incident is resolved when customer impact has stopped and monitoring has been stable for 30 minutes. Run `/owl incident resolve` to close the channel to new alerts.

Every SEV1 and SEV2 gets a blameless postmortem. The draft is due within 5 working days and is reviewed at the Thursday reliability meeting. Action items go into the RELY project in the tracker, and each one must have an owner and a due date.
