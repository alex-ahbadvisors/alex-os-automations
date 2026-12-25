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
| `color_ids` | The Google colour number(s) that mean this type, separated by commas. See "Colours" below. | `3` |
| `travel_included` | `true` = this type's buffer already covers getting there, so no travel time is added. | `true` for lunch |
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

## How the type of a meeting is decided

The checker tries these in order and stops at the first that fits:

1. **The type you picked in ClickUp** (the agenda task's "Meeting type" field; see below). This always wins.
2. **The event's colour in Vimcal or Google**, through the `color_ids` column.
3. **A flight**, recognised from the title (for example "✈️ Flight DL 607 | JFK to LAS" or "Flight to San Antonio (DL 1166)").
4. **A type word in the title**, as before.
5. **A conference**: a meeting inside a conference's dates, with someone from outside AHB, at the conference's city (see "Conferences").
6. **No type (DEFAULT)**: any other real meeting gets 10 minutes after it.

The title no longer needs the type word: a colour or the ClickUp field is enough.

**DEFAULT only applies to real meetings:** someone besides Alex is invited, it is not all-day, and Alex has not declined it. Alex's own blocks (W: Work Block, ALEX TIME), Reclaim blocks, the buffers themselves and the Mastercard daily never get it.

## Buffers in one line each

| Type | Before / after (minutes) |
|---|---|
| Steerco, Readout | 30 / 60 |
| Conference meeting | 30 / 30 |
| Kickoff | 30 / 15 |
| Lunch, Coffee | 30 / 45 (Gotham coffee 15 / 15) |
| Working session | 15 / 15 |
| BD, Intro | 0 / 15 |
| Check-in, Mastercard daily | none |
| No type (DEFAULT) | 0 / 10 |
| In person (the location is a street address or a venue) | 30 travel added on each side |
| Flight | before: travel to the airport (JFK or Newark 75, LaGuardia 30, anywhere else 45) plus time at the airport (domestic 90, international 150); after landing: 60 |

**One buffer per side.** When a meeting is in person, the travel and the type's minutes are one buffer, and its title says so: "Buffer: Acme steerco (30 travel + 60)". Travel only: "Buffer: Pilates (travel)". A flight: "Buffer: ✈️ Flight DL 607 | JFK to LAS (75 to JFK + 90 at airport)". If you delete a buffer, that side stays off for that meeting, travel included.

**In person** means the location looks like a street address ("14 E 60th St"), a postcode, or a named kind of place (restaurant, hotel, studio, club, convention center). A video link, "Zoom", "Teams", "Meet", "Webex", a phone number or any web address means not in person. When in doubt it counts as **not** in person, so add the street address to the event if you want travel time.

**Flights:** domestic or international is decided by where the flight lands. If the checker cannot read the airport, it assumes a domestic flight and 75 minutes to the airport, and the buffer title ends "check airports". Kendra's dry-run message flags it too.

## Colours (Kendra fills this in on 1/4)

Pick one colour per type in Vimcal, then write its number in the `color_ids` column of that row. Two types may share a colour only if they share buffers (Steerco and Readout can). Leave **Graphite (8)** free: the buffers use it.

| Number | Google colour | Type (fill in) |
|---|---|---|
| 1 | Lavender | |
| 2 | Sage | |
| 3 | Grape | |
| 4 | Flamingo | (already used for flights on Alex's calendar; flights are found by title, so no number is needed) |
| 5 | Banana | (already used for "Business Development / New People" in Vimcal: BD or Intro?) |
| 6 | Tangerine | |
| 7 | Peacock | |
| 8 | Graphite | buffers, do not use |
| 9 | Blueberry | |
| 10 | Basil | |
| 11 | Tomato | |

Suggested start: Steerco and Readout one colour, Conference one colour. Everything else can keep using title words.

## Conferences

A second table, **Conferences**, next to Calendar Rules. One row per conference: `name`, `city`, `start_date`, `end_date` (YYYY-MM-DD) and `active` (`true` or `false`). The first row is CES 2027, Las Vegas, 2027-01-05 to 2027-01-08.

During those dates, a meeting counts as a **Conference meeting** (30 / 30) when someone from outside AHB is invited **and** its location names the city (or the conference). A type you picked, a colour or a type word in the title still wins: "Lunch with Acme" at CES is a lunch. Add a row before each trip; set `active` to `false` afterwards.

## Setting the type in ClickUp

Every real meeting already gets an agenda task in ClickUp (list **Meeting Agendas**). Those tasks now carry a **Meeting type** dropdown: Steerco, Readout, Kickoff, Working session, Conference, Regular. Pick one, and within 15 minutes `[C3] Meeting Type Sync` copies it onto the calendar event (out of sight, in a hidden field). The buffers then follow. "Regular" means: no special type, keep the 10-minute default even if the title or colour says otherwise. The title is never changed.

To take a type back, pick another one (Regular for "none"). Clearing the field leaves the last type on the event.

**Create the field (once, Alex or Kendra, about 5 minutes):**
1. Open the Meeting Agendas list in ClickUp. Click **+** at the right end of the column headers, then **Dropdown**.
2. Name it exactly `Meeting type`. Add the options, in this order and spelled exactly like this: `Steerco`, `Readout`, `Kickoff`, `Working session`, `Conference`, `Regular`. Save.
3. Copy the field's ID: in the list, click the field's column header → **⋯** → **Copy field ID** (if your ClickUp has no such entry, send the builder a link to one task and the builder reads it from the API).
4. In n8n, **Overview → Variables**, set `ClickUp_Meeting_Type_Field_Id` to that ID.

If you add an option later, it does nothing until it is mapped: tell the builder, or add it to the n8n variable `Meeting_Type_Option_Map` as `{"Option name": "RULE_ID"}`. C3 tells you once a day about a task whose option it does not know.

**The "Needs a meeting type" view (once, Kendra, about 5 minutes).** It shows every newly booked meeting that has no type yet. In the Meeting Agendas list, click **+ View → List**, name it `Needs a meeting type`, then **Filter**:
- **Due date** is between **today** and **14 days from today** (if ClickUp offers no 14-day choice, use a custom date range starting today; an agenda task is due the day before its meeting, so this is the next two weeks of meetings);
- **Meeting type** is **Not set**;
- **Status** is **Not closed** (optional).

Sort by **Due date**, ascending. Save the view, and pin it. Every morning, work down the list: pick a type, or pick Regular. A task leaves the view as soon as it has a type.

## The three edits you will make most

**Change a buffer.** Find the row, change `buffer_before_min` or `buffer_after_min`, press Enter. Done.

**Add a meeting type.** Click **+ Add row**. Fill at least `rule_id`, `meeting_type`, `title_keywords`, `priority` and `active` = `true`. Then use that word in titles when you book.

**Turn a rule off for a while.** Set `active` to `false`. Set it back to `true` when you want it again.

**Change the travel time or the default.** The `TRAVEL` row holds the travel minutes (30 / 30) and the `DEFAULT` row the no-type buffer (0 / 10). Set `active` to `false` on either to switch it off. The `FLIGHT` row's `buffer_after_min` is the time after landing; switch it off the same way.

## Booking habit that makes this work

Set the type in the ClickUp **Meeting type** field (or by colour in Vimcal). A type word in the title still works: **Readout, Steerco, Kickoff, Lunch, Coffee, Working session, Check-in, BD, Intro, Conference**. Use **one** type word per title. "BD coffee" counts as **Coffee**, because Coffee comes first in priority. Careful with "conference call": the word "conference" makes it a Conference meeting (30 / 30); set the type in ClickUp instead.

Add the street address to in-person meetings, so travel time is added.

## What you will see in Slack

- **Rule break** (from `[C1] Calendar Rule Check`): one DM per event, naming the rule, what's wrong and a suggested fix. It does not repeat the same flag. If the exception applies, ignore it.
- **Buffer dry run** (from `[C2] Calendar Buffers`, first week only): a DM listing the buffers it *would* add, move or remove. Nothing is written to the calendar until Alex switches it on. Tell Alex if a buffer looks wrong. A ⚠️ line under a flight means the airport could not be read.
- **Meeting type plan** (from `[C3] Meeting Type Sync`, until Alex switches it on): a DM listing the types it *would* write onto events, and once a day any agenda task it had to skip (an unknown option, a task with no gCal ID, a deleted event).
- Double-bookings still come from `[R2d]` in #scheduling, as before.

## If something looks wrong

- A flag on a meeting that is fine: check the title. A stray type word ("intro" in "Intro to Q1 plan") triggers that row. Rename the event or ignore the flag.
- No flags at all for a day you know breaks a rule: check the row is `active` = `true` and the title has the type word.
- Anything else: post in Alex's orchestrator pane with the event name and the time.
