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
4. **A type word in the title**, as before. These words in a title cancel the type word: **prep, dry run, internal, pre-read, rehearsal** ("Steerco prep (internal)" and "Readout dry run" are ordinary meetings), and **virtual** for Lunch and Coffee. A type you picked in ClickUp or a colour still wins.
5. **A conference**: a meeting inside a conference's dates, with someone from outside AHB, at the conference's city (see "Conferences").
6. **No type (DEFAULT)**: any other real meeting gets 10 minutes after it.

The title no longer needs the type word: a colour or the ClickUp field is enough.

**Buffers need a real meeting** (a deliberate choice, Alex 12/25): someone besides Alex is invited. Meeting rooms and Alex's other addresses (Gmail, 3CV, his Mastercard address) do not count. It must not be all-day, free or declined.
- **Alex's own appointments** (no one else invited) get **travel only**: 30 before and 30 after when the location is an address or a venue ("Dentist, 123 Main St"), and nothing otherwise. A solo "Lunch" gets no lunch buffer.
- **Exceptions:** flights, and **Bradford training**, which always get their own buffer.
- **Never any buffer:** work blocks (W: Work Block), ALEX TIME, Out of office, all-day events, Reclaim blocks, the buffers themselves, and the Mastercard daily.

**DEFAULT (10 after)** is for real meetings with no type. A type whose row writes no buffer (Check-in, Europe) gets the DEFAULT too. Only a row with `strict_buffers` = `true` and 0 / 0 (the Mastercard daily) means "no buffer at all".

**Copies of one meeting.** When Vimcal copies a meeting onto another of Alex's calendars, only one copy gets buffers: the one with guests, or else the oldest.

**Next to each other.** A buffer never runs into another meeting or another meeting's buffer. When two meetings are close, the gap is shared: the later meeting's "before" buffer takes what it needs first, and the earlier meeting's "after" buffer gets the rest. When a meeting is added, moved or deleted, the meetings just before and after it (same day, or within two hours) are re-checked too.

## Buffers in one line each

| Type | Before / after (minutes) |
|---|---|
| Steerco, Readout | 30 / 60 |
| Conference meeting | 30 / 30 |
| Kickoff | 30 / 15 |
| Lunch, Coffee | 30 / 45 (Gotham coffee 15 / 15) |
| Working session | 15 / 15 |
| BD, Intro | 0 / 15 |
| Check-in (with a guest) | 0 / 10 (the default) |
| Mastercard daily ("P+ Daily Connect") | none |
| Bradford training ("P: Bradford Training") | 0 / 30, never extra travel; lower `buffer_after_min` to 15 if that is enough |
| No type (DEFAULT) | 0 / 10 |
| In person (the location is a street address or a venue) | 30 travel added on each side; Alex's own appointments get only this |
| Flight | before: travel to the airport (JFK or Newark 75, LaGuardia 30, anywhere else 45) plus time at the airport (domestic 90, international 150); after landing: 60 |

**One buffer per side.** When a meeting is in person, the travel and the type's minutes are one buffer, and its title says so: "Buffer: Acme steerco (30 travel + 60)". Travel only: "Buffer: Pilates (travel)". A flight: "Buffer: ✈️ Flight DL 607 | JFK to LAS (75 to JFK + 90 at airport)". If you delete a buffer, that side stays off for that meeting, travel included.

**In person** means the location looks like a street address ("14 E 60th St", "15 Hudson Yards", "Park Ave & 59th", "Calle de Alcalá 42", "Av. Apoquindo 4700"), a postcode, a kind of place (restaurant, hotel, studio, club, convention center) or a known place (Grand Central, the big Las Vegas hotels). A video link, "Zoom", "Teams", "Meet", "Webex", a phone number or any web address means not in person. When in doubt it counts as **not** in person, so add the street address to the event if you want travel time.

**Flights** are found by a flight number ("DL 607", "United 123"), a ✈, or "Flight to / Flight: / Flight |", together with an airport or a city it knows. Words like review, plan, risk, prep or call mean it is not a flight ("Flight plan review"). A flight is international when either airport is outside the US (San Juan and the other US territories count as US). If the checker cannot read the departure airport, or reads the same airport at both ends, it assumes 75 minutes to the airport and the buffer title ends "check airports". Kendra's message flags it too. A buffer that is already over is never written.

## Colours (Kendra fills this in on 1/4)

Pick one colour per type in Vimcal, then write its number in the `color_ids` column of that row. Only use colours that nothing else uses yet (see the table: four are taken). Two types may share a colour only if they share buffers (Steerco and Readout can). Write plain numbers 1 to 11, no leading zero: a wrong value ("05", "12") is ignored and listed in your morning message from the checker.

| Number | Google colour | Type (fill in) |
|---|---|---|
| 1 | Lavender | |
| 2 | Sage | |
| 3 | Grape | |
| 4 | Flamingo | taken: flights (found by title, so no number is needed) |
| 5 | Banana | taken: Vimcal label "Business Development / New People" |
| 6 | Tangerine | |
| 7 | Peacock | |
| 8 | Graphite | taken: the buffers themselves |
| 9 | Blueberry | taken: Vimcal label "Family / Personal" (Bradford sessions) |
| 10 | Basil | |
| 11 | Tomato | taken: Vimcal label "Client" (the Mastercard daily). Mapping it to a type would type every client meeting |

Suggested start: Steerco and Readout one colour, Conference one colour. Everything else can keep using title words.

## Conferences

A second table, **Conferences**, next to Calendar Rules. One row per conference: `name`, `city`, `venues` (comma list), `start_date`, `end_date` (YYYY-MM-DD) and `active` (`true` or `false`). The first row is CES 2027, Las Vegas, 2027-01-05 to 2027-01-08, with the venues ARIA, Wynn, Venetian, LVCC, Las Vegas Convention Center, Bellagio, Cosmopolitan, Fontainebleau and Resorts World.

During those dates (in the conference's own time, so a late Vegas dinner on the last day still counts), a meeting is a **Conference meeting** (30 / 30) when someone from outside AHB is invited **and** its location names the city, the conference or one of the venues as a whole word. A video location never counts. The word "conference" in a title does **not** make a meeting a conference meeting ("Conference call with Bob" is ordinary). A type you picked, a colour or a type word in the title still wins: "Lunch with Acme" at CES is a lunch. Add a row before each trip; set `active` to `false` afterwards. A row the checker cannot read (a date not in YYYY-MM-DD, no city or venues) is listed in your morning message.

## Setting the type in ClickUp

Every real meeting already gets an agenda task in ClickUp (list **Meeting Agendas**). Those tasks now carry a **Meeting type** dropdown: Steerco, Readout, Kickoff, Working session, Conference, Regular. Pick one, and within 15 minutes `[C3] Meeting Type Sync` copies it onto the calendar event (out of sight, in a hidden field). The buffers then follow. "Regular" means: no special type, keep the 10-minute default even if the title or colour says otherwise. The title is never changed.

To take a type back, clear the field: within 15 minutes C3 removes it from the event, and the title and colour decide again. Pick **Regular** to force "no type" even when the title or colour says otherwise.

C3 writes nothing, and tells you once a day, when an option has no type yet, when its type is switched off in Calendar Rules (`active` = `false`), when a task has no gCal ID, or when **two agenda tasks point at the same meeting** (fix one of them; neither is written until then). Before Alex switches C3 on, it messages you once per change it would make.

**Create the field (once, Alex or Kendra, about 5 minutes):**
1. Open the Meeting Agendas list in ClickUp. Click **+** at the right end of the column headers, then **Dropdown**.
2. Name it exactly `Meeting type`. Add the options, in this order and spelled exactly like this: `Steerco`, `Readout`, `Kickoff`, `Working session`, `Conference`, `Regular`. Save.
3. Copy the field's ID: in the list, click the field's column header → **⋯** → **Copy field ID** (if your ClickUp has no such entry, send the builder a link to one task and the builder reads it from the API).
4. In n8n, **Overview → Variables**, set `ClickUp_Meeting_Type_Field_Id` to that ID.

If you add an option later, it does nothing until it is mapped: tell the builder, or add it to the n8n variable `Meeting_Type_Option_Map` as `{"Option name": "RULE_ID"}`. C3 tells you once a day about a task whose option it does not know.

**The "Needs a meeting type" view (once, Kendra, about 5 minutes).** It shows every newly booked meeting that has no type yet. Every agenda task has a due date (the day before its meeting; [R2a] sets it when it creates the task and again when the meeting moves), so the date filter catches them all. In the Meeting Agendas list, click **+ View → List**, name it `Needs a meeting type`, then **Filter**:
- **Due date** is between **today** and **14 days from today** (if ClickUp offers no 14-day choice, use a custom date range starting today; an agenda task is due the day before its meeting, so this is the next two weeks of meetings);
- **Meeting type** is **Not set**;
- **Status** is **Not closed** (optional).

Sort by **Due date**, ascending. Save the view, and pin it. Every morning, work down the list: pick a type, or pick Regular. A task leaves the view as soon as it has a type.

## The three edits you will make most

**Change a buffer.** Find the row, change `buffer_before_min` or `buffer_after_min`, press Enter. Done.

**Add a meeting type.** Click **+ Add row**. Fill at least `rule_id`, `meeting_type`, `title_keywords`, `priority` and `active` = `true`. Then use that word in titles when you book.

**Turn a rule off for a while.** Set `active` to `false`. Set it back to `true` when you want it again.

**Change the travel time or the default.** The `TRAVEL` row holds the travel minutes (30 / 30) and the `DEFAULT` row the no-type buffer (0 / 10). Set `active` to `false` on either to switch it off. The `FLIGHT` row's `buffer_after_min` is the time after landing; switch it off the same way. Do not delete the `DEFAULT`, `TRAVEL`, `FLIGHT` or `STEERCO` rows or the `color_ids` and `travel_included` columns: if one goes missing, the checker uses the built-in values and messages you once a day until it is back.

## Booking habit that makes this work

Set the type in the ClickUp **Meeting type** field (or by colour in Vimcal). A type word in the title still works: **Readout, Steerco, Kickoff, Lunch, Coffee, Working session, Check-in, BD, Intro**. Conference meetings come from ClickUp, a colour or the Conferences table, never from the title. Use **one** type word per title. "BD coffee" counts as **Coffee**, because Coffee comes first in priority.

Add the street address to in-person meetings, so travel time is added.

## What you will see in Slack

- **Rule break** (from `[C1] Calendar Rule Check`): one DM per event, naming the rule, what's wrong and a suggested fix. It does not repeat the same flag. If the exception applies, ignore it.
- **Buffer dry run** (from `[C2] Calendar Buffers`, first week only): a DM listing the buffers it *would* add, move or remove, and the neighbouring meetings it would re-check. Nothing is written to the calendar until Alex switches it on. Tell Alex if a buffer looks wrong. A ⚠️ line under a flight means the airport could not be read.
- **Rules table check** (from C1 or C2, at most once a day): a missing row or column, a bad colour number, or a Conferences row it cannot read.
- **Meeting type plan** (from `[C3] Meeting Type Sync`, until Alex switches it on): a DM listing the types it *would* write onto events, and once a day any agenda task it had to skip (an unknown option, a task with no gCal ID, a deleted event).
- Double-bookings still come from `[R2d]` in #scheduling, as before.

## If something looks wrong

- A flag on a meeting that is fine: check the title. A stray type word ("intro" in "Intro to Q1 plan") triggers that row. Rename the event or ignore the flag.
- No flags at all for a day you know breaks a rule: check the row is `active` = `true` and the title has the type word.
- Anything else: post in Alex's orchestrator pane with the event name and the time.

## Unknown airport

The airport list lives in `n8n/code-nodes/calendar-rules-engine.js` (`CR_US_AIRPORTS`, `CR_NON_US_AIRPORTS`, `CR_AIRPORT_NAMES`, `CR_INTL_CITIES`), not in a table.

1. **Caught.** A flight with a ✈ or a flight number but no airport on the list is still treated as a flight. It gets the longest buffers: 75 min to the airport and 150 min there.
2. **Seen.** The C2 message says "airport not recognized … add it to the airport list". The [8] Daily Brief's Calendar line also names the flight ("Unknown airport on 1 flight (…)").
3. **Fixed.** Alex or Kendra tells the n8n-ops pane the city. The pane adds the code and city, adds the city to the airport test in `scripts/tests/test_calendar_rules.py`, and rebuilds. Alex then re-imports C1 and C2, which takes about 5 minutes.

If the list starts changing more than once a month, move it to a Data Table so Kendra can add a row without a re-import.
