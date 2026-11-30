import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { Button } from '@/components/ui/button';
import { api, errorMessage } from '@/features/account/api';
import type { CatalogItem } from '@/features/catalog/contracts';
import { slotSchema, slotLabel, type Slot } from './contracts';

const ranked = z.object({
  slot: slotSchema,
  score: z.number(),
  components: z.record(z.string(), z.number()),
});
const resultSchema = z.object({
  slots: z.array(ranked),
  baseline: z.array(ranked),
  baseline_score: z.number(),
  recommended_score: z.number(),
  status: z.enum(['optimal', 'feasible', 'fallback', 'empty']),
  candidate_count: z.number(),
  truncated: z.boolean(),
  warnings: z.array(z.string()),
  timezone: z.string(),
  elapsed_ms: z.number(),
  solver_ms: z.number(),
});
const labels = {
  gaps: 'Reduce gaps',
  workload: 'Balance staff workload',
  switching: 'Keep familiar resources',
  resources: 'Prefer selected resource',
  preference: 'Respect customer preferences',
};
type Weights = Record<keyof typeof labels, number>;

export function RecommendationsPanel({
  workspaceId,
  search,
  items,
  locked,
  onSelect,
  onReset,
}: {
  workspaceId: string;
  search: string;
  items: CatalogItem[];
  locked: boolean;
  onSelect: (slot: Slot) => void;
  onReset: () => void;
}) {
  const [weights, setWeights] = useState<Weights>({
    gaps: 3,
    workload: 2,
    switching: 1,
    resources: 1,
    preference: 3,
  });
  const [from, setFrom] = useState('09:00');
  const [to, setTo] = useState('17:00');
  const [preferred, setPreferred] = useState('');
  const [employee, setEmployee] = useState('');
  const [resource, setResource] = useState('');
  const [command, setCommand] = useState<object | null>(null);
  const reset = () => {
    setCommand(null);
    onReset();
  };
  const result = useQuery({
    queryKey: ['recommendations', workspaceId, command],
    enabled: command !== null,
    retry: false,
    queryFn: async () =>
      resultSchema.parse(
        await api(
          `/workspaces/${workspaceId}/recommendations`,
          'POST',
          command,
        ),
      ),
  });
  const minutes = (time: string) => {
    const [h = 0, m = 0] = time.split(':').map(Number);
    return h * 60 + m;
  };
  const params = new URLSearchParams(search);
  const names = new Map(items.map((i) => [i.id, i.data.name]));
  return (
    <section
      className="panel settings-form"
      aria-label="Scheduling recommendations"
    >
      <h3>Find a better fit</h3>
      <p>
        Compare alternatives for this appointment. The time window is required;
        preferences and priorities help rank feasible times. Existing
        appointments stay in place.
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          onReset();
          const next = {
            query: {
              service_id: params.get('service_id'),
              location_id: params.get('location_id'),
              start: params.get('start'),
              duration_minutes: Number(params.get('duration_minutes')),
              employee_id: params.get('employee_id'),
              exclude_booking_id: params.get('exclude_booking_id'),
            },
            weights,
            window_start: minutes(from),
            window_end: minutes(to),
            preferred_minute: preferred ? minutes(preferred) : null,
            preferred_employee_id: employee || null,
            preferred_resource_ids: resource ? [resource] : [],
            count: 5,
          };
          if (JSON.stringify(command) === JSON.stringify(next))
            void result.refetch();
          else setCommand(next);
        }}
      >
        <fieldset disabled={locked}>
          <div className="catalog-row">
            <label>
              Earliest recommended start
              <input
                type="time"
                required
                value={from}
                onChange={(e) => {
                  setFrom(e.target.value);
                  reset();
                }}
              />
            </label>
            <label>
              Latest recommended finish
              <input
                type="time"
                required
                value={to}
                onChange={(e) => {
                  setTo(e.target.value);
                  reset();
                }}
              />
            </label>
            <label>
              Preferred start time (optional)
              <input
                type="time"
                value={preferred}
                onChange={(e) => {
                  setPreferred(e.target.value);
                  reset();
                }}
              />
            </label>
          </div>
          <label>
            Preferred employee (optional)
            <select
              value={employee}
              onChange={(e) => {
                setEmployee(e.target.value);
                reset();
              }}
            >
              <option value="">No preference</option>
              {items
                .filter(
                  (i) =>
                    i.data.kind === 'staff' &&
                    i.data.active &&
                    i.data.location_id === params.get('location_id'),
                )
                .map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.data.name}
                  </option>
                ))}
            </select>
          </label>
          <label>
            Preferred resource (optional)
            <select
              value={resource}
              onChange={(e) => {
                setResource(e.target.value);
                reset();
              }}
            >
              <option value="">No preference</option>
              {items
                .filter(
                  (i) =>
                    i.data.kind === 'resources' &&
                    i.data.active &&
                    i.data.location_id === params.get('location_id'),
                )
                .map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.data.name}
                  </option>
                ))}
            </select>
          </label>
          <details>
            <summary>Adjust priorities</summary>
            <p>
              0 ignores a preference; 10 gives it the greatest weight. Safety
              and availability rules always apply.
            </p>
            {(Object.keys(labels) as (keyof Weights)[]).map((key) => (
              <label key={key}>
                {labels[key]}
                <input
                  type="number"
                  min="0"
                  max="10"
                  required
                  value={weights[key]}
                  onChange={(e) => {
                    setWeights({ ...weights, [key]: Number(e.target.value) });
                    reset();
                  }}
                />
              </label>
            ))}
          </details>
          <Button disabled={result.isFetching || minutes(from) >= minutes(to)}>
            Recommend times
          </Button>
        </fieldset>
      </form>
      {command && result.isFetching && (
        <p role="status">Comparing available times…</p>
      )}
      {command && result.isError && (
        <p role="alert">{errorMessage(result.error)}</p>
      )}
      {command && result.data && !result.isFetching && (
        <>
          <p role="status">
            Compared {result.data.candidate_count} feasible options in{' '}
            {Math.round(result.data.elapsed_ms)} ms.{' '}
            {result.data.status === 'fallback'
              ? 'Ranking was unavailable; showing earliest available times.'
              : result.data.status === 'feasible'
                ? 'Showing a good result within the time limit.'
                : result.data.status === 'empty'
                  ? 'No times fit this window.'
                  : 'Ranking complete.'}
          </p>
          <p>
            Combined preference cost: {result.data.recommended_score}, versus{' '}
            {result.data.baseline_score} for earliest available times. Lower is
            better within this search.
          </p>
          {result.data.truncated && (
            <p>
              Search reached its 500-option limit. Narrow the date or required
              staff to compare a smaller set.
            </p>
          )}
          {result.data.warnings.length > 0 && (
            <p role="alert">
              Some schedules could not be evaluated. Review scheduling setup.
            </p>
          )}
          <div
            className="booking-slots"
            role="group"
            aria-label="Recommended times"
          >
            {result.data.slots.map((item) => (
              <Button
                key={`${item.slot.starts_at}:${item.slot.employee_id}`}
                variant="outline"
                disabled={locked}
                onClick={() => onSelect(item.slot)}
              >
                {slotLabel(item.slot.starts_at, result.data.timezone)} ·{' '}
                {names.get(item.slot.employee_id)} · Cost {item.score}
              </Button>
            ))}
          </div>
          <p>
            Choose one time and review before confirming. Recommendations do not
            reserve capacity.
          </p>
        </>
      )}
    </section>
  );
}
