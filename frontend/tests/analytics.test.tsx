import type { ReactNode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { expect, test, vi } from 'vitest';
import { AnalyticsPage } from '../src/features/analytics/AnalyticsPage';
import { Attendance } from '../src/features/bookings/Attendance';
import { api } from '../src/features/account/api';
import type { Booking } from '../src/features/bookings/contracts';

vi.mock('../src/features/account/api', async (original) => ({
  ...(await original<typeof import('../src/features/account/api')>()),
  api: vi.fn(),
}));
vi.mock('../src/features/bookings/data', () => ({
  loadBookingConfig: async () => ({ locations: [], items: [] }),
}));
vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children: ReactNode }) => (
    <div>{children}</div>
  ),
  BarChart: () => <div>Chart</div>,
  Bar: () => null,
  CartesianGrid: () => null,
  Tooltip: () => null,
  XAxis: () => null,
  YAxis: () => null,
}));
const id = '11111111-1111-4111-8111-111111111111';
const report = {
  timezone: 'Europe/Berlin',
  start: '2026-11-01',
  end: '2026-11-30',
  computed_at: '2026-12-01T10:00:00Z',
  total: 0,
  confirmed: 0,
  completed: 0,
  cancelled: 0,
  no_show: 0,
  unrecorded_past: 0,
  cancellation_rate: null,
  no_show_rate: null,
  estimated_revenue: [],
  trends: [],
  hours: [],
  services: [],
  utilization: [],
  warnings: [],
};
function show(child: ReactNode) {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      {child}
    </QueryClientProvider>,
  );
}

test('empty rates remain unavailable and unapplied filters disable export', async () => {
  vi.mocked(api).mockReset().mockResolvedValue(report);
  show(
    <AnalyticsPage
      workspace={{
        id,
        name: 'Office',
        slug: 'office',
        timezone: 'Europe/Berlin',
        role: 'owner',
      }}
    />,
  );
  expect(await screen.findAllByText('Not available')).toHaveLength(2);
  expect(screen.getByText(/No appointments start/)).toBeVisible();
  expect(
    screen.getByRole('button', { name: 'Download analytics CSV' }),
  ).toBeEnabled();
  await userEvent.clear(screen.getByLabelText('Analytics start date'));
  await userEvent.type(
    screen.getByLabelText('Analytics start date'),
    '2026-11-01',
  );
  expect(
    screen.getByRole('button', { name: 'Download analytics CSV' }),
  ).toBeDisabled();
  await userEvent.click(
    screen.getByRole('button', { name: 'Apply analytics filters' }),
  );
  await waitFor(() =>
    expect(vi.mocked(api).mock.calls.at(-1)?.[0]).toContain('start=2026-11-01'),
  );
});

const booking: Booking = {
  id,
  service_id: id,
  location_id: id,
  customer_name: 'Jamie',
  status: 'confirmed',
  version: 1,
  service_name: 'Visit',
  price_minor: 2500,
  currency: 'EUR',
  slot: {
    starts_at: '2026-11-01T09:00:00Z',
    ends_at: '2026-11-01T09:30:00Z',
    occupied_from: '2026-11-01T09:00:00Z',
    occupied_until: '2026-11-01T09:45:00Z',
    employee_id: id,
    employee_unit_id: id,
    resources: [],
  },
};
test('attendance requires confirmation and retries uncertain writes with the same key', async () => {
  vi.mocked(api)
    .mockReset()
    .mockRejectedValueOnce(new TypeError('Connection lost'))
    .mockResolvedValue({ ...booking, status: 'no_show', version: 2 });
  const saved = vi.fn();
  show(
    <Attendance
      booking={booking}
      workspaceId={id}
      onSaved={saved}
      disabled={false}
    />,
  );
  await userEvent.click(
    screen.getByRole('button', { name: 'Record attendance' }),
  );
  expect(api).not.toHaveBeenCalled();
  await userEvent.selectOptions(
    screen.getByLabelText('Attendance outcome'),
    'no_show',
  );
  await userEvent.click(
    screen.getByRole('button', { name: 'Confirm attendance' }),
  );
  await screen.findByRole('alert');
  expect(screen.getByLabelText('Attendance outcome')).toBeDisabled();
  await userEvent.click(
    screen.getByRole('button', { name: 'Retry attendance' }),
  );
  await waitFor(() =>
    expect(saved).toHaveBeenCalledWith(
      expect.objectContaining({ status: 'no_show' }),
    ),
  );
  expect(vi.mocked(api).mock.calls[0]?.[4]).toBe(
    vi.mocked(api).mock.calls[1]?.[4],
  );
});
