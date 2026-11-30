import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorMessage } from '@/features/account/api';

const schema = z.object({
  due: z.number(),
  scheduled: z.number(),
  failed: z.number(),
  delivered: z.number(),
  active_waitlist: z.number(),
  worker_recent: z.boolean(),
});

export function NotificationStatus({ workspaceId }: { workspaceId: string }) {
  const status = useQuery({
    queryKey: ['notification-status', workspaceId],
    queryFn: async () =>
      schema.parse(
        await api(`/workspaces/${workspaceId}/notifications/status`),
      ),
    refetchInterval: 15000,
  });
  return (
    <section aria-label="Appointment communication">
      <h3>Appointment communication</h3>
      {status.isPending && <p>Checking delivery status…</p>}
      {status.isError && <p>{errorMessage(status.error)}</p>}
      {status.data && (
        <>
          <p>
            {status.data.worker_recent
              ? 'Background delivery is running.'
              : 'Background delivery has not completed a check recently. Ask your administrator to check the delivery service.'}
          </p>
          <p>
            {status.data.due} ready to send · {status.data.scheduled} scheduled
            · {status.data.delivered} sent · {status.data.active_waitlist}{' '}
            active waitlist requests
          </p>
          {status.data.failed > 0 && (
            <p role="alert">
              {status.data.failed} messages need attention after repeated
              delivery failures. Ask your administrator to review delivery
              errors.
            </p>
          )}
        </>
      )}
    </section>
  );
}
