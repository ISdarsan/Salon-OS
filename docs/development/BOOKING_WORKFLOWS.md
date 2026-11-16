# Booking Workflows

## 1. Status lifecycle

```
                 confirm (appointment.confirm)
   PENDING ─────────────────────────────► CONFIRMED ──start (progress)──► IN_PROGRESS ──complete──► COMPLETED
      │ reject (confirm; reason)               │  │                                                   (final)
      │ withdraw (own, while pending)          │  └─ no-show (update) ─► NO_SHOW (final)
      ▼                                        └──── cancel (cancel; reason) ─► CANCELLED (final)
   CANCELLED (final)
```
- Customer-created bookings **start PENDING** and are never auto-confirmed.
- Appointments created by staff start PENDING too unless the creator holds `appointment.confirm` and ticks "Confirm immediately". Walk-ins are CONFIRMED when the registrant may confirm.
- Final states cannot change (service + database trigger). Nothing can return to PENDING.
- Every transition writes history (who, when, from → to, reason) and an audit event; cancellation and no-show keep the row.
- Rescheduling and reassigning keep the status; they write `rescheduled` / `assigned` history.

## 2. Roles

| Who | Can |
|---|---|
| **Receptionist** (branch) | create, edit, reschedule, assign, confirm/reject, cancel, no-show, start/complete, add internal notes, register walk-ins, check availability, view the branch calendar |
| **Branch manager** | everything above in their branches, plus manage schedules, attendance corrections and leave approval |
| **Owner** | organization-wide |
| **Staff** | see **their own** appointments; start/complete their own; nothing else (no cancel/reschedule/assign/notes) |
| **Customer** | request an appointment; see **their own** bookings (never internal notes or history); withdraw a pending request; ask for a change (a note to staff — nothing changes until staff act) |

## 3. Customer request flow
1. Customer picks a branch, services, a preferred time and optionally a stylist (`POST /booking-requests`). Server forces `source=customer`, `status=PENDING`, `staff_id=NULL`; extra fields (`staff_id`, `status`) are rejected.
2. Branch members holding `appointment.confirm` get an in-app `booking_requested` notification.
3. A receptionist opens **Booking requests → Review → Confirm**. The preferred stylist is preselected; availability for each stylist is shown (available / not available with reasons / cannot be verified). They can choose someone else; the customer's preference stays on record.
4. Conflict (stylist already booked, on leave, outside hours) → the refusal explains why; schedule-only reasons can be overridden by someone with `appointment.assign`.
5. Confirmation notifies the customer (and the assigned stylist). A decline requires a reason and notifies the customer.

## 4. Receptionist-created appointment
Calendar → **New appointment**: choose/enter customer (a customer record needs no login), services, start (and optionally end), stylist, notes, optional "Confirm immediately". If a service has no confirmed duration the form says so, shows no end time, and the booking is flagged for manual scheduling.

## 5. Walk-ins
**Walk-ins → Register walk-in**: existing customer or a new name/phone (no account), services, optional stylist. Arrival time = server time now; `source=walk_in`; state is *Waiting* until started (*Being served*), then *Done*. Billing and payment are not part of this phase.

## 6. Rescheduling and cancelling
- Staff: appointment panel → *Reschedule* (new start, optional reason) re-runs the conflict/availability rules excluding the booking itself; *Cancel* needs a reason and a confirmation step.
- Customer: *Ask for a change* sends a message (history + notification to confirmers); *Withdraw request* is available only while pending.

## 7. Notifications created (in-app only)
`booking_requested`, `booking_confirmed`, `booking_rejected`, `appointment_rescheduled`, `appointment_cancelled`, `appointment_upcoming` (CLI job), `change_requested`, `leave_requested`, `leave_approved`, `leave_rejected`. Recipients are derived by permission/ownership; the actor is never notified of their own action. **No SMS, WhatsApp, e-mail or push provider is configured, and nothing external is sent.**

## 8. Error behaviour you will see
| Situation | Response |
|---|---|
| Stylist already booked | 409 `appointment_conflict` + `reasons` |
| Stylist off / on leave / outside hours / on break | 409 `stylist_unavailable` + `reasons` + `overridable` |
| Stylist not assigned to the branch | 422 |
| Final state change attempted | 409 `invalid_transition` |
| Not permitted / not visible | 403 / 404 (a booking you cannot see is a 404) |
