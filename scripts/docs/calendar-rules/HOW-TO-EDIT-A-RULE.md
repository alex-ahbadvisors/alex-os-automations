# How to edit a calendar rule

For Kendra. One page. Alex's calendar rules now live in one table in n8n. Change the table and the rule checker, the buffer maker and the scheduling-reply times all follow on the next run. You never touch a workflow.

## Where the rules are

1. Open n8n in your browser at this address (the Copy button copies it):

```
https://ahbadvisors.app.n8n.cloud
```

2. In the left bar, click **Overview**, then the **Data tables** tab.
3. Click **Calendar Rules**. One row is one kind of meeting.

## What each column means

| Column | What to put in it | Example |
|---|---|---|
| `rule_id` | A short name. Don't change it once set; the Slack flags quote it. | `READOUT` |
| `meeting_type` | The plain name. | `Readout` |
| `title_keywords` | The word(s) in an event title that mean this type, separated by commas. Plurals match too ("Readouts"). | `readout` |
| `location_keywords` | Optional. The row only applies when the location also has this word. | `gotham` |
| `buffer_before_min` / `buffer_after_min` | Minutes that must stay clear before and after. | `30` / `15` |
| `strict_buffers` | `true` = flag anything booked inside the buffer. `false` = buffers are a wish, not a rule. | `true` |
| `min_duration_min` | Optional shortest booking. | `60` for lunch |
| `preferred_days` | First-choice days, e.g. `Tue, Wed, Thu`. Leave blank for any. | `Tue, Wed, Thu` |
| `allowed_days` | Every day it may go on. Outside these, the checker flags it. | `Tue, Wed, Thu, Fri` |
| `earliest_start` / `latest_start` | Optional, 24-hour time. | `08:30` / `12:00` |
| `preferred_start` | Optional first-choice start time for the reply times. | `09:00` |
| `day_group` | `client` or `bd`. A day with both gets flagged. | `client` |
| `important` | `true` for meetings that need space from each other. | `true` |
| `min_gap_important_min` | Minutes between two important meetings on one day. | `60` |
| `not_same_day_as` | A title word that should not share the day. | `alex time` |
| `creates_buffers` | `true` = the buffer maker puts "Buffer: …" events on the calendar for this type. | `true` |
| `priority` | Who wins a clash. **Lower number wins.** 1 client commitments · 3 readouts and kickoffs · 4 regular meetings · 5 BD, intros, Europe · **6 = a block that gives way** (work blocks, Alex Time). | `3` |
| `active` | `false` switches the row off without deleting it. | `true` |
| `exceptions` | Plain words. It appears in your Slack flag so you remember when to ignore it. | "Client's only time wins" |
| `source` | Where the rule came from (meeting notes). | `B1, D1` |

## The three edits you will make most

**Change a buffer.** Find the row, change `buffer_before_min` or `buffer_after_min`, press Enter. Done.

**Add a meeting type.** Click **+ Add row**. Fill at least `rule_id`, `meeting_type`, `title_keywords`, `priority` and `active` = `true`. Then use that word in titles when you book.

**Turn a rule off for a while.** Set `active` to `false`. Set it back to `true` when you want it again.

## Booking habit that makes this work

Put the type word in the title when you book: **Readout, Kickoff, Lunch, Coffee, Working session, Check-in, BD, Intro**. If the title has no type word, the checker treats it as an ordinary meeting and checks nothing. Use **one** type word per title. "BD coffee" counts as **Coffee**, because Coffee comes first in priority.

## What you will see in Slack

- **Rule break** (from `[C1] Calendar Rule Check`): one DM per event, naming the rule, what's wrong and a suggested fix. It does not repeat the same flag. If the exception applies, ignore it.
- **Buffer dry run** (from `[C2] Calendar Buffers`, first week only): a DM listing the buffers it *would* add, move or remove. Nothing is written to the calendar until Alex switches it on. Tell Alex if a buffer looks wrong.
- Double-bookings still come from `[R2d]` in #scheduling, as before.

## If something looks wrong

- A flag on a meeting that is fine: check the title. A stray type word ("intro" in "Intro to Q1 plan") triggers that row. Rename the event or ignore the flag.
- No flags at all for a day you know breaks a rule: check the row is `active` = `true` and the title has the type word.
- Anything else: post in Alex's orchestrator pane with the event name and the time.
