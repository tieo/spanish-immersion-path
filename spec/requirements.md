# Immersion requirements

## Statements

| ID | Learner's words | Source | State |
| --- | --- | --- | --- |
| S1 | “I think I dropped it for a month now.” | Daily learning habit, 2026-12-30 | Reported |
| S2 | “sometimes I would have liked to do a little bit. But it's now so many words that it's hard to pick it up again.” | Daily learning habit, 2026-12-30 | Reported |
| S3 | “I'm never reminded to do it, so I'm just never doing it.” | Daily learning habit, 2026-12-30 | Reported |
| S4 | “Listen first” | Daily learning habit, 2026-12-30 | Accepted |
| S5 | “obv configurable, default 18:00” | Daily learning habit, 2026-12-30 | Accepted |

## Needs

- N1 (S1, S2, S4). When I feel like doing a little Spanish after time away, I want to start with listening so I can practice without clearing the vocabulary backlog.
- N2 (S3, S5). When I have forgotten to practice, I want a phone reminder at a time I can set so I can fit in a little Spanish.

## Requirements

| ID | Need | Requirement | Verification and data |
| --- | --- | --- | --- |
| R1 | N1 | When the learner opens the daily reminder, Immersion shall open the short listening session. | Open the notification while the production learner state includes an unfinished Anki session. Verify that listening opens directly and the saved session can still be resumed. Reads catalog and learner state. |
| R2 | N1 | When the learner completes two minutes of daily listening, Immersion shall record that day's practice. | Play a clip for two minutes and verify daily completion after a reload. Needs a daily listening record. |
| R3 | N2 | While phone reminders are enabled and practice is outstanding, Immersion shall send a reminder at the learner's configured local time, defaulting to 18:00. | Observe delivery with the PWA closed, then change the time and verify the adjusted delivery. Needs device subscription and reminder settings. |
| R4 | N2 | While practice is complete for the local day, Immersion shall skip that day's reminder. | Complete listening before the configured time and verify the reminder is skipped. Reads practice and reminder schedules. |
