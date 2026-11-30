import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';
import { Button } from '@/components/ui/button';
import { api, errorMessage } from '@/features/account/api';
import { useRequestAction } from '@/features/bookings/useBookingAction';
import { slotLabel } from '@/features/bookings/contracts';
import {
  customerBooking,
  type CustomerBooking,
  type PortalCatalog,
} from './contracts';

const entrySchema = z.object({
  id: z.string().uuid(),
  status: z.enum(['waiting', 'offered', 'accepted', 'expired', 'withdrawn']),
  preferences: z.object({
    service_id: z.string(),
    location_id: z.string(),
    start: z.string(),
    days: z.number(),
  }),
  offer_starts_at: z.string().nullable(),
  offer_expires_at: z.string().nullable(),
  booking_id: z.string().nullable(),
});
type Entry = z.infer<typeof entrySchema>;

function Offer({
  entry,
  slug,
  catalog,
  refresh,
  onSaved,
}: {
  entry: Entry;
  slug: string;
  catalog: PortalCatalog;
  refresh: () => void;
  onSaved: (booking: CustomerBooking) => void;
}) {
  const accept = useRequestAction(
    (booking: CustomerBooking) => {
      refresh();
      onSaved(booking);
    },
    refresh,
    customerBooking.parse,
  );
  const withdraw = useRequestAction(refresh, refresh, entrySchema.parse);
  const locked = accept.locked || withdraw.locked;
  const expired = Boolean(
    entry.offer_expires_at && Date.parse(entry.offer_expires_at) <= Date.now(),
  );
  return (
    <article className="panel">
      <h3>
        {catalog.services.find((s) => s.id === entry.preferences.service_id)
          ?.name ?? 'Requested service'}
      </h3>
      <p>
        {entry.preferences.start} · {entry.preferences.days} day(s) ·{' '}
        {expired && entry.status === 'offered' ? 'expired' : entry.status}
      </p>
      {entry.status === 'offered' && entry.offer_starts_at && (
        <>
          <p>
            {slotLabel(
              entry.offer_starts_at,
              catalog.locations.find(
                (l) => l.id === entry.preferences.location_id,
              )?.timezone ?? 'UTC',
            )}
          </p>
          <p>
            Accept by{' '}
            {entry.offer_expires_at &&
              new Date(entry.offer_expires_at).toLocaleTimeString()}
            . This time is not reserved; availability is checked when you
            accept.
          </p>
          <Button
            disabled={locked || expired}
            onClick={() =>
              accept.submit(`/public/${slug}/waitlist/${entry.id}/accept`, {})
            }
          >
            Accept offer
          </Button>
        </>
      )}
      {['waiting', 'offered'].includes(entry.status) && (
        <Button
          variant="outline"
          disabled={locked}
          onClick={() =>
            withdraw.submit(`/public/${slug}/waitlist/${entry.id}/withdraw`, {})
          }
        >
          Withdraw request
        </Button>
      )}
      {accept.isError && <p role="alert">{errorMessage(accept.error)}</p>}
      {withdraw.isError && <p role="alert">{errorMessage(withdraw.error)}</p>}
      {accept.locked && !accept.isPending && (
        <Button onClick={accept.retryCommand}>Retry acceptance</Button>
      )}
      {withdraw.locked && !withdraw.isPending && (
        <Button onClick={withdraw.retryCommand}>Retry withdrawal</Button>
      )}
    </article>
  );
}

export function WaitlistPanel({
  slug,
  userId,
  catalog,
  onSaved,
}: {
  slug: string;
  userId: string;
  catalog: PortalCatalog;
  onSaved: (booking: CustomerBooking) => void;
}) {
  const cache = useQueryClient();
  const [serviceId, setService] = useState(catalog.services[0]?.id ?? '');
  const service = catalog.services.find((s) => s.id === serviceId);
  const [locationId, setLocation] = useState(service?.location_ids[0] ?? '');
  const [employeeId, setEmployee] = useState('');
  const [duration, setDuration] = useState(service?.duration_minutes ?? 30);
  const [start, setStart] = useState('');
  const [days, setDays] = useState(1);
  const [from, setFrom] = useState('09:00');
  const [to, setTo] = useState('17:00');
  const [name, setName] = useState('');
  const [message, setMessage] = useState('');
  const refresh = () => {
    void cache.invalidateQueries({ queryKey: ['waitlist', slug, userId] });
  };
  const join = useRequestAction(
    () => {
      setMessage(
        'You joined the waitlist. We will email you when a matching time is available.',
      );
      refresh();
    },
    refresh,
    entrySchema.parse,
  );
  const entries = useQuery({
    queryKey: ['waitlist', slug, userId],
    queryFn: async () =>
      z.array(entrySchema).parse(await api(`/public/${slug}/waitlist`)),
    refetchInterval: 10000,
  });
  const minutes = (time: string) => {
    const [h = 0, m = 0] = time.split(':').map(Number);
    return h * 60 + m;
  };
  return (
    <section className="panel settings-form" aria-label="Your waitlist">
      <h2>Your waitlist</h2>
      <p>
        Choose up to seven days and a daily time window. Offers expire after 15
        minutes and do not reserve a time.
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          join.submit(`/public/${slug}/waitlist`, {
            service_id: serviceId,
            location_id: locationId,
            employee_id: employeeId || null,
            duration_minutes: duration,
            customer_name: name.trim(),
            start,
            days,
            window_start: minutes(from),
            window_end: minutes(to),
          });
        }}
      >
        <fieldset disabled={join.locked}>
          <label>
            Waitlist service
            <select
              value={serviceId}
              onChange={(e) => {
                const next = catalog.services.find(
                  (s) => s.id === e.target.value,
                );
                setService(e.target.value);
                setDuration(next?.duration_minutes ?? 30);
                setLocation(next?.location_ids[0] ?? '');
                setEmployee('');
              }}
            >
              {catalog.services.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Waitlist location
            <select
              value={locationId}
              onChange={(e) => {
                setLocation(e.target.value);
                setEmployee('');
              }}
            >
              {catalog.locations
                .filter((l) => service?.location_ids.includes(l.id))
                .map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.name} ({l.timezone})
                  </option>
                ))}
            </select>
          </label>
          <label>
            Preferred staff
            <select
              value={employeeId}
              onChange={(e) => setEmployee(e.target.value)}
            >
              <option value="">Any qualified staff member</option>
              {catalog.staff
                .filter((s) => s.location_id === locationId)
                .map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
            </select>
          </label>
          <label>
            Duration in minutes
            <input
              type="number"
              required
              min={service?.duration_minutes}
              max={service?.maximum_duration_minutes}
              step={service?.duration_step_minutes}
              value={duration}
              onChange={(e) => setDuration(Number(e.target.value))}
            />
          </label>
          <label>
            First preferred date
            <input
              type="date"
              required
              value={start}
              onChange={(e) => setStart(e.target.value)}
            />
          </label>
          <label>
            Number of days
            <input
              type="number"
              required
              min="1"
              max="7"
              value={days}
              onChange={(e) => setDays(Number(e.target.value))}
            />
          </label>
          <label>
            Earliest start
            <input
              type="time"
              required
              value={from}
              onChange={(e) => setFrom(e.target.value)}
            />
          </label>
          <label>
            Latest finish
            <input
              type="time"
              required
              value={to}
              onChange={(e) => setTo(e.target.value)}
            />
          </label>
          <label>
            Name for the appointment
            <input
              required
              maxLength={100}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <Button
            disabled={!service || !name.trim() || minutes(to) <= minutes(from)}
          >
            Join waitlist
          </Button>
        </fieldset>
      </form>
      {message && <p role="status">{message}</p>}
      {join.isError && <p role="alert">{errorMessage(join.error)}</p>}
      {join.locked && !join.isPending && (
        <Button onClick={join.retryCommand}>Retry joining</Button>
      )}
      {entries.isPending && <p role="status">Loading waitlist…</p>}
      {entries.isError && <p role="alert">{errorMessage(entries.error)}</p>}
      {entries.data?.map((entry) => (
        <Offer
          key={entry.id}
          entry={entry}
          slug={slug}
          catalog={catalog}
          refresh={refresh}
          onSaved={onSaved}
        />
      ))}
    </section>
  );
}
