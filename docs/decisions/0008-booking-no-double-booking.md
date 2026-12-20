# 0008 — Booking without double booking

## Context
Two customers (or two messages of one customer, or the bot and the owner) can try to book the
same time at the same moment. "Check if free, then insert" in application code is a race:
both requests can see the slot free and both insert.

## Decision
- The **database** enforces it with an exclusion constraint:
  `EXCLUDE USING gist (business_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&)
  WHERE (status = 'booked')` — no two *booked* appointments of a business may overlap.
  `[)` (half-open) means 10:00–10:30 and 10:30–11:00 do not overlap. Cancelled rows are
  ignored, so a cancelled slot can be booked again. Needs the `btree_gist` extension for the
  `=` on an integer inside a GiST index.
- The application still checks availability first (fast, friendly error), then inserts inside
  a SAVEPOINT; if the constraint fires the savepoint is rolled back, the outer transaction
  (conversation, messages) survives and the model gets `SlotTaken` with a hint to re-list.
  `test_concurrent_bookings_only_one_wins` runs 5 concurrent bookings: exactly one wins.
- Found by that test: two *concurrent* conflicting inserts wait on each other's uncommitted
  row, and Postgres resolves it as a **deadlock** (SQLSTATE 40P01) rather than a constraint
  violation (23P01). Both codes mean "someone else got this slot", so both become
  `SlotTaken`; the savepoint rollback releases the loser's row and the winner continues.
- Slots: opening hours per weekday in `businesses.settings.opening_hours`
  (default Sat–Thu 10:00–20:00, Friday closed), 30-min grid, 60-min minimum notice, 30-day
  horizon, all in the business timezone (Africa/Cairo); stored as UTC `timestamptz`.
- One chair per business (no staff/rooms). Max 3 upcoming appointments per customer (abuse).
- Tools take `service_id`; the (short) list of services is put in the system prompt, which
  saves a tool round-trip (~1 s) per booking.

## Trade-offs
- Exclusion constraints are Postgres-specific (fine: we are on Postgres for pgvector too).
- Modelling one resource per business is the simplest correct thing; multiple dentists would
  add a `resource_id` to the constraint (`resource_id WITH =`).
- A unique index on `(business_id, starts_at)` would be simpler but only catches identical
  start times, not overlaps of different durations.
