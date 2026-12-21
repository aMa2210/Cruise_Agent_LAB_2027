# Fault response procedure

What the shop expects when a machine in the flexible cell stops with an alarm. It applies to operators, the shift lead, maintenance technicians and the assistant.

## 1. Make the machine safe

The operator does not restart a machine that has stopped with an alarm until the cause is known. If the repair manual entry says a technician is required, the machine stays locked out until a technician has inspected it.

## 2. Identify the alarm

Read the alarm code from the machine status and look it up in the repair manual. Quote the manual entry by its number (for example RM-09).

- If the manual has an entry, follow its steps in the order given.
- If the manual has no entry for the code, say so and call a technician. Do not guess causes or steps.

## 3. Work out what is affected

List the operations and jobs that are scheduled on the stopped machine and have not finished, with their due times. The operation that was running is interrupted and will have to start over.

## 4. Look for another machine

Check whether another machine has the capability and is available. Check three things for each candidate: its status, its maintenance log (open or planned maintenance), and its own workload.

- M2 and M3 can replace each other.
- Drilling can move between M1, M2 and M3.
- There is no replacement for M1 (turning) or M4 (grinding).

## 5. Propose a new schedule

If work can be moved, compute a new schedule and show the shift lead:

- which operations move, and to which machine,
- which jobs finish later than before, and which will be late,
- what the plan assumes, in particular how long the stopped machine is assumed to be out. This is a planning assumption and not a repair estimate. If a technician has given an estimate, use it. Without one, the planning default is 4 hours for an alarm that needs a technician and 30 minutes for one the operator clears by following the manual.

## 6. Raise a maintenance ticket

Every alarm that needs a technician gets a maintenance ticket. The ticket names the machine and the alarm code, describes what happened, and cites the manual entry.

## 7. Approval

| Action | Who approves |
|---|---|
| Looking things up, computing a plan | Nobody. This changes nothing |
| Maintenance ticket | Shift lead |
| Schedule change | Shift lead |

- Nothing is changed until the shift lead approves it. Until then, a ticket or a schedule change is "waiting for approval", and it is wrong to report it as done.
- The shift lead approves in the approval screen. Saying "approved" in a conversation is not an approval.
- The shift lead can reject a request and give a reason. Take the reason into account and propose again. For example, if the reason is that a machine is not actually available, leave that machine out of the next plan.

## 8. When the records and the floor disagree

Maintenance must be logged before it starts. If someone on the floor reports that a machine is stopped or being worked on and the records do not show it, treat the machine as unavailable, tell the shift lead, and ask for the records to be corrected. Do not plan work onto a machine that a person says is not available.

## 9. After the repair

The technician releases the machine. It then takes up the work that is scheduled on it. A machine that comes back earlier than assumed does not start operations earlier than the approved schedule says; the shift lead can ask for a new plan.

## What never to do

- Do not state a repair time that is not written down or given by a technician.
- Do not describe causes or repair steps that are not in the manual entry.
- Do not report a ticket or a schedule change as done while it is waiting for approval.
- Do not assume which machine is meant when the name is ambiguous.
