# Analytics and attendance

Owners and managers can open **Analytics**, apply a date range and optional
location, employee, service and resource filters, then download the report as CSV.
Filters combine with AND. Reports cover 1–93 inclusive calendar days, using the
workspace timezone or the selected location's timezone. UTC boundaries are local
midnights, so daylight-saving days have their actual elapsed duration.

## Appointment metrics

The count cohort contains appointments whose start falls in the report interval.
Total includes confirmed, completed, cancelled and no-show appointments. Outcomes
are explicitly recorded; passing an end time never automatically means completed.
Past confirmed appointments appear as outcomes unrecorded.

- Cancellation rate: cancelled / total × 100.
- Recorded no-show rate: no-show / (completed + no-show) × 100.
- Zero denominators return null, displayed as **Not available**.
- Estimated service revenue: receipt prices for confirmed and completed bookings,
  grouped by currency, excluding cancellations and no-shows. This is booked value,
  not collected payments. CSV amounts are currency minor units.
- Daily trends include all statuses and zero-fill days. Popular services and local
  start-hour counts exclude cancellations. Repeated DST hours share one hour bucket.

## Capacity utilization

Reservations come from historical booking assignment snapshots and include buffers.
Confirmed, completed and no-show appointments reserve time; cancellations do not.
Intervals are clipped to the report range and merged per capacity unit. A booking
starting outside the count cohort can therefore contribute utilization.

Eligible capacity uses current active units and current location/item schedules,
excluding breaks, holidays, closures, leave and maintenance. With a service filter,
staff qualifications (including expiry) and resource requirements also apply.
Eligible minutes are elapsed working minutes multiplied by active unit capacity.
Utilization is reserved minutes intersecting eligible unit time / eligible minutes.
Reservations outside current eligible time are reported separately. Inactive items
or zero eligible time produce null utilization, not zero percent. Invalid DST schedule
boundaries produce a warning and unavailable utilization for the affected item.

Historical configuration is not reconstructed. Changing working hours or capacity
can change past utilization results. This measures reserved capacity, not actual
attendance duration or productivity. Employee/resource filters narrow their own
capacity rows; other rows show the selected appointments' share of eligible capacity.

## Attendance writes

After an appointment ends, owners/managers can explicitly confirm **Completed** or
**No-show** in Bookings. These outcomes are final in this phase; there is no correction
endpoint. The shared booking transaction checks workspace access, current version,
end time and UUID idempotency key. Concurrent decisions cannot overwrite each other.
An uncertain UI response retains the original command and key for retry.

Outcome recording increments booking/calendar revisions and writes an audit event.
It retains buffered allocations, including any remaining after-buffer. It sends no
new customer email. Closed bookings cannot be cancelled or rescheduled.

Migration `0009_attendance` expands the appointment status constraint. Downgrade
intentionally fails if completed/no-show records exist, rather than rewriting data.

## API, export and limits

Under `/api/v1/workspaces/{workspace_id}`:

- `GET /analytics`: required ISO `start` and `end`; optional `location_id`,
  `employee_id`, `service_id`, `resource_id` UUIDs.
- `GET /analytics/export.csv`: the same filters and calculation.
- `POST /bookings/{appointment_id}/outcome`: `{version, status}` where status is
  `completed` or `no_show`; UUID `Idempotency-Key`, session and CSRF protections apply.

Reports require a verified owner/manager, validate filter ownership, and read a
consistent workspace snapshot. Calculation runs after releasing the transaction.
The scan permits at most 10,000 nearby appointments and 1,000 catalog items; exceeding
a limit returns an explicit 422 rather than silently truncating metrics.

Export recalculates at download time, so concurrent changes can differ from the
displayed snapshot. CSV quotes all cells and prefixes formula-triggering values
(`=`, `+`, `-`, `@`, including leading whitespace, or leading tab/CR/LF) with an
apostrophe. It includes aggregate metrics and catalog labels, not customer names or
email addresses. All chart values also have accessible text/table representations.

## Verification

Pure fixtures cover rates, currency totals, buffered capacity, breaks/leave,
qualification expiry, closures, zero denominators, crossing date boundaries,
23/25-hour DST days and CSV formula prefixes. PostgreSQL integration tests cover
attendance timing, authorization, retries, concurrent outcomes and report/export
isolation. UI tests cover unavailable rates, unapplied filters and uncertain-write
retries. Full-stack desktop/mobile tests apply filters, render charts and download
the actual CSV.
