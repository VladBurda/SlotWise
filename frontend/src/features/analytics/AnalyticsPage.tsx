import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Button } from '@/components/ui/button';
import {
  api,
  errorMessage,
  getUser,
  type Workspace,
} from '@/features/account/api';
import { loadBookingConfig } from '@/features/bookings/data';
import { localDay } from '@/features/bookings/contracts';
import './analytics.css';

const utilization = z.object({
  id: z.string(),
  name: z.string(),
  kind: z.enum(['staff', 'resources']),
  eligible_minutes: z.number(),
  reserved_minutes: z.number(),
  eligible_reserved_minutes: z.number(),
  outside_eligible_minutes: z.number(),
  utilization_percent: z.number().nullable(),
});
const reportSchema = z.object({
  timezone: z.string(),
  start: z.string(),
  end: z.string(),
  computed_at: z.string(),
  total: z.number(),
  confirmed: z.number(),
  completed: z.number(),
  cancelled: z.number(),
  no_show: z.number(),
  unrecorded_past: z.number(),
  cancellation_rate: z.number().nullable(),
  no_show_rate: z.number().nullable(),
  estimated_revenue: z.array(
    z.object({ currency: z.string(), minor_units: z.number() }),
  ),
  trends: z.array(
    z.object({
      day: z.string(),
      total: z.number(),
      completed: z.number(),
      cancelled: z.number(),
      no_show: z.number(),
    }),
  ),
  hours: z.array(z.object({ hour: z.string(), appointments: z.number() })),
  services: z.array(
    z.object({ id: z.string(), name: z.string(), appointments: z.number() }),
  ),
  utilization: z.array(utilization),
  warnings: z.array(z.string()),
});
const percentage = (value: number | null) =>
  value === null ? 'Not available' : `${value}%`;

function Chart({
  title,
  data,
  label,
  value,
}: {
  title: string;
  data: Record<string, unknown>[];
  label: string;
  value: string;
}) {
  return (
    <section className="panel analytics-chart" aria-label={title}>
      <h3>{title}</h3>
      <div style={{ height: 280, minWidth: 0 }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} accessibilityLayer>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey={label} tick={{ fontSize: 11 }} />
            <YAxis />
            <Tooltip />
            <Bar dataKey={value} fill="#236b59" isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

export function AnalyticsPage({ workspace }: { workspace: Workspace }) {
  const today = localDay(new Date().toISOString(), workspace.timezone);
  const [start, setStart] = useState(today.slice(0, 8) + '01');
  const [end, setEnd] = useState(today);
  const [location, setLocation] = useState('');
  const [employee, setEmployee] = useState('');
  const [service, setService] = useState('');
  const [resource, setResource] = useState('');
  const draft = new URLSearchParams({ start, end });
  for (const [key, value] of [
    ['location_id', location],
    ['employee_id', employee],
    ['service_id', service],
    ['resource_id', resource],
  ])
    if (value) draft.set(key!, value);
  const [search, setSearch] = useState(() => draft.toString());
  const root = `/workspaces/${workspace.id}/analytics`;
  const config = useQuery({
    queryKey: ['booking-config', workspace.id],
    queryFn: () => loadBookingConfig(workspace.id),
  });
  const report = useQuery({
    queryKey: ['analytics', workspace.id, search],
    queryFn: async () => reportSchema.parse(await api(`${root}?${search}`)),
    retry: false,
  });
  const download = useMutation({
    mutationFn: async () => {
      await getUser();
      const response = await fetch(`/api/v1${root}/export.csv?${search}`, {
        credentials: 'same-origin',
      });
      if (!response.ok)
        throw new Error(
          'The export could not be downloaded. Refresh the report and try again.',
        );
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = 'slotwise-analytics.csv';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
  });
  const data = report.data;
  return (
    <div className="analytics-page">
      <section className="panel settings-form">
        <p className="eyebrow">BUSINESS OVERVIEW</p>
        <h2>Analytics</h2>
        <p>
          Review appointment outcomes, estimated booked value and reserved
          capacity. Choose up to 93 days.
        </p>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (search === draft.toString()) void report.refetch();
            else setSearch(draft.toString());
          }}
        >
          <div className="catalog-row">
            <label>
              Analytics start date
              <input
                type="date"
                required
                value={start}
                onChange={(e) => setStart(e.target.value)}
              />
            </label>
            <label>
              Analytics end date
              <input
                type="date"
                required
                min={start}
                value={end}
                onChange={(e) => setEnd(e.target.value)}
              />
            </label>
          </div>
          <div className="catalog-row">
            <label>
              Analytics location
              <select
                value={location}
                onChange={(e) => setLocation(e.target.value)}
              >
                <option value="">All locations</option>
                {config.data?.locations.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.name}
                  </option>
                ))}
              </select>
            </label>
            {(
              [
                ['employee', 'Employee', 'staff', employee, setEmployee],
                ['service', 'Service', 'services', service, setService],
                ['resource', 'Resource', 'resources', resource, setResource],
              ] as const
            ).map(([key, label, kind, selected, update]) => (
              <label key={key}>
                {label} filter
                <select
                  value={selected}
                  onChange={(e) => update(e.target.value)}
                >
                  <option value="">All {label.toLowerCase()}s</option>
                  {config.data?.items
                    .filter((i) => i.data.kind === kind)
                    .map((i) => (
                      <option key={i.id} value={i.id}>
                        {i.data.name}
                      </option>
                    ))}
                </select>
              </label>
            ))}
          </div>
          <div className="form-actions">
            <Button disabled={report.isFetching}>
              Apply analytics filters
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={
                !data ||
                report.isFetching ||
                report.isError ||
                search !== draft.toString() ||
                download.isPending
              }
              onClick={() => download.mutate()}
            >
              Download analytics CSV
            </Button>
          </div>
        </form>
        {config.isError && <p role="alert">{errorMessage(config.error)}</p>}
        {report.isFetching && <p role="status">Calculating analytics…</p>}
        {report.isError && <p role="alert">{errorMessage(report.error)}</p>}
        {download.isError && <p role="alert">{errorMessage(download.error)}</p>}
      </section>
      {data && !report.isFetching && !report.isError && (
        <>
          <p role="status">
            Report: {data.start} – {data.end} · {data.timezone}
          </p>
          <div className="analytics-kpis">
            {[
              ['Total appointments', data.total],
              ['Completed', data.completed],
              ['Confirmed', data.confirmed],
              ['Cancelled', data.cancelled],
              ['No-shows', data.no_show],
              ['Cancellation rate', percentage(data.cancellation_rate)],
              ['Recorded no-show rate', percentage(data.no_show_rate)],
              ['Past outcomes unrecorded', data.unrecorded_past],
            ].map(([label, value]) => (
              <section className="panel" key={label}>
                <h3>{label}</h3>
                <strong>{value}</strong>
              </section>
            ))}
          </div>
          <section className="panel">
            <h3>Estimated service revenue</h3>
            <p>
              Confirmed and completed appointments at their booked prices;
              excludes cancellations and no-shows. Not payments received.
            </p>
            {data.estimated_revenue.length ? (
              data.estimated_revenue.map((r) => (
                <p key={r.currency}>
                  {new Intl.NumberFormat(undefined, {
                    style: 'currency',
                    currency: r.currency,
                  }).format(
                    r.minor_units / (r.currency === 'JPY' ? 1 : 100),
                  )}{' '}
                  ({r.currency})
                </p>
              ))
            ) : (
              <p>No estimated revenue in this selection.</p>
            )}
          </section>
          {data.total === 0 && (
            <p className="panel">
              No appointments start in this selection. Utilization may still
              include appointments crossing the date boundary.
            </p>
          )}
          {data.warnings.map((warning) => (
            <p key={warning} role="alert">
              {warning}
            </p>
          ))}
          <div className="analytics-charts">
            <Chart
              title="Appointment trends"
              data={data.trends}
              label="day"
              value="total"
            />
            <Chart
              title="Peak appointment start hours"
              data={data.hours}
              label="hour"
              value="appointments"
            />
            <Chart
              title="Popular services (top 12)"
              data={data.services.slice(0, 12)}
              label="name"
              value="appointments"
            />
            <Chart
              title="Staff utilization (first 12)"
              data={data.utilization
                .filter(
                  (i) => i.kind === 'staff' && i.utilization_percent !== null,
                )
                .slice(0, 12)}
              label="name"
              value="utilization_percent"
            />
            <Chart
              title="Resource utilization (first 12)"
              data={data.utilization
                .filter(
                  (i) =>
                    i.kind === 'resources' && i.utilization_percent !== null,
                )
                .slice(0, 12)}
              label="name"
              value="utilization_percent"
            />
          </div>
          <section className="panel">
            <h3>Capacity details</h3>
            <p>
              Percentages use eligible reserved unit-minutes divided by eligible
              capacity. All rows are available below, including those not shown
              in charts.
            </p>
            <div className="analytics-table">
              <table>
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Type</th>
                    <th>Eligible minutes</th>
                    <th>Reserved minutes</th>
                    <th>Outside eligible time</th>
                    <th>Utilization</th>
                  </tr>
                </thead>
                <tbody>
                  {data.utilization.map((row) => (
                    <tr key={row.id}>
                      <td>{row.name}</td>
                      <td>{row.kind}</td>
                      <td>{row.eligible_minutes}</td>
                      <td>{row.reserved_minutes}</td>
                      <td>{row.outside_eligible_minutes}</td>
                      <td>{percentage(row.utilization_percent)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <section className="panel">
            <h3>Metric definitions</h3>
            <p>
              Appointment counts use start dates in the displayed timezone.
              Cancellation rate is cancellations divided by all selected
              appointments. No-show rate uses only recorded completed and
              no-show outcomes; past confirmed appointments stay unrecorded.
            </p>
            <p>
              Utilization includes buffered reservations for confirmed,
              completed and no-show appointments, clipped to the date range.
              Current schedules, capacity, qualifications (when filtering by
              service), breaks, leave, closures and maintenance define eligible
              time. Historical configuration is not reconstructed. Zero eligible
              time is unavailable, not zero percent.
            </p>
            <p>
              Filters restrict appointments together. Employee and resource
              filters restrict their corresponding capacity rows; other rows
              show the selected appointments’ share of eligible capacity.
              Cancelled appointments are excluded from utilization, popular
              services and start-hour charts. Each currency is reported
              separately.
            </p>
            <details>
              <summary>View chart data as text</summary>
              <h4>Daily appointments</h4>
              {data.trends.map((row) => (
                <p key={row.day}>
                  {row.day}: {row.total} total, {row.completed} completed,{' '}
                  {row.cancelled} cancelled, {row.no_show} no-show
                </p>
              ))}
              <h4>Start hours</h4>
              {data.hours.map((row) => (
                <p key={row.hour}>
                  {row.hour}: {row.appointments}
                </p>
              ))}
              <h4>Services</h4>
              {data.services.map((row) => (
                <p key={row.id}>
                  {row.name}: {row.appointments}
                </p>
              ))}
            </details>
          </section>
        </>
      )}
    </div>
  );
}
