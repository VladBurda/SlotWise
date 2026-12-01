import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { errorMessage } from '@/features/account/api';
import { type Booking } from './contracts';
import { useBookingAction } from './useBookingAction';

export function Attendance({
  booking,
  workspaceId,
  onSaved,
  disabled,
}: {
  booking: Booking;
  workspaceId: string;
  onSaved: (booking: Booking) => void;
  disabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState('completed');
  const action = useBookingAction(onSaved, () => {});
  if (!open)
    return (
      <Button
        variant="outline"
        disabled={disabled}
        onClick={() => setOpen(true)}
      >
        Record attendance
      </Button>
    );
  return (
    <section aria-label="Record appointment attendance">
      <p>
        Record the observed outcome. This action is final; it will update
        analytics.
      </p>
      <label>
        Attendance outcome
        <select
          disabled={action.locked}
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="completed">Completed</option>
          <option value="no_show">No-show</option>
        </select>
      </label>
      <Button
        disabled={action.locked || disabled}
        onClick={() =>
          action.submit(
            `/workspaces/${workspaceId}/bookings/${booking.id}/outcome`,
            { version: booking.version, status },
          )
        }
      >
        Confirm attendance
      </Button>
      <Button
        variant="outline"
        disabled={action.locked}
        onClick={() => setOpen(false)}
      >
        Close attendance form
      </Button>
      {action.isError && <p role="alert">{errorMessage(action.error)}</p>}
      {action.locked && !action.isPending && (
        <Button onClick={action.retryCommand}>Retry attendance</Button>
      )}
    </section>
  );
}
