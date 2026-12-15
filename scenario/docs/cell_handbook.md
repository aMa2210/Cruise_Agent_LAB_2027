# Cell handbook

A short description of the flexible machining cell for anyone who works with it, including the assistant. The cell is fictional and was built for a teaching demo.

## What the cell does

The cell machines small batches of metal parts to order: shafts, housings, flanges, brackets, plates, gear blanks and covers. Each order is a job. A job is a fixed sequence of operations, and each operation needs one capability (turning, milling, drilling or grinding) for a planned number of minutes. Every job has a due time.

## Machines

| ID | Machine | Capabilities | People also call it |
|---|---|---|---|
| M1 | CNC lathe | turning, drilling | machine 1, the lathe |
| M2 | CNC mill | milling, drilling | machine 2, the first mill |
| M3 | CNC mill | milling, drilling | machine 3, the second mill |
| M4 | Grinder | grinding | machine 4, the grinder |

- M2 and M3 are the same model and can take over each other's work.
- Drilling can be done on M1, M2 or M3.
- Turning can only be done on M1 and grinding only on M4. If either of them stops, that work waits.
- A machine works on one operation at a time. An operation that is interrupted starts over from the beginning.
- "The mill" does not say which machine is meant. Ask whether it is M2 or M3.

## Parts and routings

These are the jobs on the order book for the scenario day. Durations are planned minutes.

| Job | Part | Routing | Due |
|---|---|---|---|
| J01 | Shaft A | turning 60, milling 90, grinding 45 | 13:30 |
| J02 | Housing B | milling 120, drilling 40 | 13:00 |
| J03 | Flange C | turning 45, drilling 30, grinding 30 | 13:00 |
| J04 | Bracket D | milling 80, drilling 30 | 15:00 |
| J05 | Shaft E | turning 70, milling 60, grinding 50 | 16:00 |
| J06 | Plate F | milling 100, grinding 40 | 17:00 |
| J07 | Gear blank G | turning 50, milling 70, drilling 20, grinding 40 | 18:00 |
| J08 | Cover H | milling 60, drilling 25 | 19:00 |

Operations are numbered within the job: J01-1 is the first operation of J01, J01-2 the second. The operations of a job run strictly in order. The routing fixes the capability, and the schedule decides which machine does it and when.

## Time

- The cell runs continuously, shift after shift. The day shift starts at 08:00.
- Times are written as a day and a clock time, for example `Day 1 10:30`. Day 1 starts at 08:00 on the scenario date.
- A job is late if its last operation ends after its due time. Lateness is counted in minutes.

## People

| Role | What they do |
|---|---|
| Operator | Runs the machines, sees alarms first, carries out the manual steps that do not need a technician |
| Shift lead | Owns the schedule. Approves or rejects schedule changes and maintenance tickets. Decides whether a machine is available when the records are in doubt |
| Maintenance technician | Inspects and repairs machines, and gives repair estimates after looking at the machine |

The assistant works for the operators and the shift lead. It reads the records, explains what they say, and prepares tickets and schedule changes. It does not decide anything: every ticket and every schedule change waits for the shift lead.

## Records

| Record | What it holds |
|---|---|
| Schedule | For every operation: machine, planned or actual start and end, and state (not started, in progress, interrupted, done) |
| Machine status | For every machine: running, idle, down or in maintenance; the active alarm, if any |
| Repair manual | Alarm codes with likely causes and steps. See `repair_manual.md` |
| Maintenance log | Past and planned maintenance, by machine, with the alarm code where there was one |
| Tickets | Maintenance tickets that have been approved |

Things the records do not hold:

- **Repair times.** Nobody knows how long a repair will take until a technician has looked at the machine. Neither the manual nor the maintenance log gives durations.
- **Anything a person has not entered.** Maintenance is supposed to be logged before it starts. When a person on the floor says something different from the records, the person is right about the floor, and the records need correcting.

## Alarm codes

Alarm codes have four digits. The first digit gives the group:

| Codes | Group |
|---|---|
| 1xxx | Safety and supplies: emergency stop, door, lubrication, hydraulics, air |
| 2xxx | Axes and spindle |
| 3xxx | Tools and tool changer |
| 4xxx | Coolant and chips |
| 5xxx | Grinding wheel |

A machine that raises an alarm stops, and the operation it was working on is interrupted.
