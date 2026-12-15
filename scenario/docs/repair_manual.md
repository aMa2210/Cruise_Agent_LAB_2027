# Repair manual: alarm codes

Flexible cell, machines M1 to M4. One entry per alarm code, numbered RM-01 to RM-20.

Each entry gives the likely causes and the steps to take. The manual does not say how long a repair takes: that depends on what the technician finds. An alarm code that is not listed here is not covered by this manual.

"Technician required: yes" means the operator must not release the machine. A maintenance technician inspects it first.

<!-- Generated from data/manual.json by scenario/documents.py. Do not edit by hand. -->

## Safety and supply alarms (1xxx)

### RM-01: alarm 1001, Emergency stop active

Applies to: CNC lathe (M1), CNC mills (M2, M3), grinder (M4)  
Technician required: no

Likely causes:

- Emergency stop button pressed
- Safety relay tripped

Steps:

1. Find out why the stop was pressed before resetting
2. Release the button and press RESET
3. Re-home all axes

### RM-02: alarm 1010, Door interlock open

Applies to: CNC lathe (M1), CNC mills (M2, M3), grinder (M4)  
Technician required: no

Likely causes:

- Door not fully closed
- Interlock switch misaligned or dirty

Steps:

1. Close the door firmly
2. Clean chips from the interlock switch
3. If the alarm stays, call maintenance to realign the switch

### RM-03: alarm 1020, Lubrication pressure low

Applies to: CNC lathe (M1), CNC mills (M2, M3), grinder (M4)  
Technician required: no

Likely causes:

- Lubricant tank empty
- Lubrication pump filter clogged
- Leaking lubrication line

Steps:

1. Check the tank level and refill with the specified way oil
2. Clean the pump filter
3. Inspect lines for leaks; do not run the machine dry

### RM-04: alarm 1035, Hydraulic pressure low

Applies to: CNC lathe (M1), CNC mills (M2, M3)  
Technician required: yes

Likely causes:

- Hydraulic oil level low
- Hydraulic pump worn
- Pressure relief valve set too low

Steps:

1. Check the oil level in the hydraulic unit
2. Read the pressure gauge and compare with the nameplate value
3. If pressure cannot be restored, call a maintenance technician

### RM-05: alarm 1042, Air pressure low

Applies to: CNC mills (M2, M3), grinder (M4)  
Technician required: no

Likely causes:

- Shop air supply dropped
- Air hose disconnected
- Filter-regulator blocked

Steps:

1. Check the shop air supply gauge
2. Reconnect or replace the hose
3. Drain and clean the filter-regulator

## Axis and spindle alarms (2xxx)

### RM-06: alarm 2010, Servo overload on a feed axis

Applies to: CNC lathe (M1), CNC mills (M2, M3), grinder (M4)  
Technician required: yes

Likely causes:

- Feed rate or depth of cut too high
- Chips packed around the way covers
- Axis ball screw binding

Steps:

1. Reduce the cutting load and retry
2. Clear chips from the way covers
3. If the axis is hard to move by handwheel, call a maintenance technician

### RM-07: alarm 2015, Axis following error

Applies to: CNC lathe (M1), CNC mills (M2, M3), grinder (M4)  
Technician required: yes

Likely causes:

- Mechanical collision
- Encoder cable damaged
- Servo gain drifted

Steps:

1. Inspect the axis for collision damage
2. Check the encoder cable and connector
3. Call a maintenance technician to check the servo parameters

### RM-08: alarm 2022, Axis overtravel

Applies to: CNC lathe (M1), CNC mills (M2, M3), grinder (M4)  
Technician required: no

Likely causes:

- Program moves beyond the travel limit
- Wrong work offset

Steps:

1. Hold the overtravel release and jog the axis back inside the limits
2. Check the work offset and the program

### RM-09: alarm 2051, Spindle drive overload

Applies to: CNC lathe (M1), CNC mills (M2, M3)  
Technician required: yes

Likely causes:

- Cutting load too high for the spindle
- Worn spindle bearing
- Spindle drive belt slipping or too tight
- Spindle drive unit fault

Steps:

1. Stop the machine and lock it out; do not restart the spindle
2. Turn the spindle by hand: roughness or noise points to the bearing
3. Check belt tension and condition
4. Read the fault code on the spindle drive unit
5. A maintenance technician must inspect the spindle before the machine is released

### RM-10: alarm 2055, Spindle overheat

Applies to: CNC lathe (M1), CNC mills (M2, M3), grinder (M4)  
Technician required: no

Likely causes:

- Spindle chiller not running
- Cooling fan blocked
- Long run at maximum speed

Steps:

1. Let the spindle cool with the machine powered on
2. Check that the chiller is running and its coolant level is correct
3. Clean the cooling fan filter

### RM-11: alarm 2060, Spindle orientation error

Applies to: CNC mills (M2, M3)  
Technician required: yes

Likely causes:

- Orientation sensor dirty or loose
- Spindle encoder fault

Steps:

1. Clean the orientation sensor
2. Run the spindle orientation command again
3. If it fails twice, call a maintenance technician

## Tool alarms (3xxx)

### RM-12: alarm 3005, Tool change timeout

Applies to: CNC mills (M2, M3)  
Technician required: no

Likely causes:

- Tool changer arm obstructed
- Air pressure too low for the changer
- Magazine position sensor fault

Steps:

1. Check for a tool stuck in the arm
2. Check the air pressure
3. Recover the changer in maintenance mode following the on-screen steps

### RM-13: alarm 3012, Tool clamp failure

Applies to: CNC lathe (M1), CNC mills (M2, M3)  
Technician required: yes

Likely causes:

- Chips on the tool taper
- Drawbar spring weak
- Clamp sensor misadjusted

Steps:

1. Remove the tool and clean the taper and the spindle nose
2. Reclamp and check the clamp signal
3. If the drawbar force is low, call a maintenance technician

### RM-14: alarm 3020, Tool life expired

Applies to: CNC lathe (M1), CNC mills (M2, M3)  
Technician required: no

Likely causes:

- Tool reached its programmed life count

Steps:

1. Replace the tool or insert
2. Measure the new tool and update the offset
3. Reset the tool life counter

### RM-15: alarm 3031, Tool breakage detected

Applies to: CNC mills (M2, M3)  
Technician required: no

Likely causes:

- Tool broken during cutting
- Tool measurement probe dirty

Steps:

1. Inspect the tool and the workpiece
2. Replace the tool and remeasure it
3. Clean the probe and check the part for damage before continuing

## Coolant and chip alarms (4xxx)

### RM-16: alarm 4002, Coolant level low

Applies to: CNC lathe (M1), CNC mills (M2, M3), grinder (M4)  
Technician required: no

Likely causes:

- Coolant consumed or evaporated
- Coolant tank leaking

Steps:

1. Refill coolant to the level mark at the specified concentration
2. Check the tank and hoses for leaks

### RM-17: alarm 4010, Coolant pump overload

Applies to: CNC lathe (M1), CNC mills (M2, M3), grinder (M4)  
Technician required: yes

Likely causes:

- Pump inlet blocked by chips
- Pump motor fault

Steps:

1. Switch off the pump and clean the inlet screen
2. Reset the motor protection switch
3. If it trips again, call a maintenance technician

### RM-18: alarm 4025, Chip conveyor jammed

Applies to: CNC lathe (M1), CNC mills (M2, M3)  
Technician required: no

Likely causes:

- Chip bundle or a dropped part caught in the conveyor

Steps:

1. Stop the conveyor
2. Run it in reverse briefly and remove the jam with a hook, never by hand
3. Restart the conveyor forward

## Grinding alarms (5xxx)

### RM-19: alarm 5003, Grinding wheel imbalance

Applies to: grinder (M4)  
Technician required: yes

Likely causes:

- Wheel worn unevenly
- Coolant soaked into a stopped wheel
- Wheel flange loose

Steps:

1. Run the wheel without coolant to spin it dry
2. Dress the wheel
3. Rebalance the wheel; a damaged wheel must be replaced by a maintenance technician

### RM-20: alarm 5010, Wheel dressing required

Applies to: grinder (M4)  
Technician required: no

Likely causes:

- Wheel loaded or glazed after the programmed number of parts

Steps:

1. Run the dressing cycle
2. Check the dresser diamond for wear
3. Reset the dressing counter
