# On-Call Policy

This policy applies to everyone on the Lanternfish production on-call rotation. It explains how the rotation works, what is expected while on call, and how on-call time is compensated.

## Rotation

The rotation is weekly and hands over every Wednesday at 11:00 Lisbon time. Each week has a primary and a secondary engineer. The secondary covers if the primary does not acknowledge a page, and takes over completely if the primary is sick.

Engineers join the rotation after 90 days with the company and after shadowing at least one full week as a third, non-paged participant.

Nobody is scheduled for more than one primary week in any rolling 5-week period. Swaps are arranged directly between engineers and must be recorded in Hootline, our paging tool, before the swap starts.

## Paging and response times

Hootline pages the primary by push notification and phone call. Response targets depend on severity:

- SEV1 (customers cannot receive container alerts): acknowledge within 5 minutes, join the incident bridge within 15 minutes.
- SEV2 (degraded service, delayed alerts or a single region affected): acknowledge within 15 minutes.
- SEV3 (no customer impact yet): handled during working hours the next business day.

If the primary does not acknowledge a SEV1 page within 7 minutes, Hootline escalates to the secondary. If neither acknowledges within 12 minutes, Hootline pages the engineering manager on duty.

Severity definitions and what to do once you have acknowledged are described in the Incident Response runbook.

## Expectations while on call

- Stay within 30 minutes of a laptop and a reliable internet connection.
- Keep your phone's do-not-disturb settings configured to let Hootline through.
- Do not deploy to production between 18:00 and 08:00 unless you are fixing an active incident; the Deploy Runbook explains the exceptions.
- Hand over at the end of your week with a short written summary in the #oncall-handover channel, listing open incidents and anything flaky.

## Compensation

On-call engineers receive a stipend of 340 EUR for each primary week and 120 EUR for each secondary week.

Time actually spent working on incidents outside 09:00 to 18:00 on weekdays, or at any time at weekends and on public holidays, is paid at 1.5 times the normal hourly rate. Log it in Burrow under the "Incident time" category within 7 days of the incident.

After a night with more than 2 hours of incident work between 23:00 and 07:00, the engineer may start the next working day at noon without using leave.
