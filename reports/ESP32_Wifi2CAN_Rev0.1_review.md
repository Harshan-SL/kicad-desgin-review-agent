# KiCad design review: ESP32_Wifi2CAN_Rev0.1

- Source: `ESP32_Wifi2CAN_Rev0.1.kicad_sch` (KiCad 10.0.4)
- Source: `ESP32_Wifi2CAN_Rev0.1.kicad_pcb` (KiCad 10.0.4)

## Summary

| Check | Errors | Warnings |
|---|---|---|
| ERC | 8 | 15 |
| DRC | 28 | 65 |

## Fix these first

1. **Unconnected items** (DRC, error) x10. Route the missing connection or check the ratsnest line.
2. **Power input not driven** (ERC, error) x6. Add a PWR_FLAG on the net or connect it to the regulator output; check the supply wiring.
3. **Drill size out of range** (DRC, error) x12. Change the drill size to the allowed range.
4. **Pin not connected** (ERC, error) x1. Wire the pin, or place a no-connect (X) flag on it if it is intentionally unused.
5. **Input pin not driven** (ERC, error) x1. Connect the net to an output pin, a pull-up or pull-down, or a power source.

## Details

### Unconnected items  [DRC, error, x10]
- Meaning: A connection that exists in the schematic is not routed on the board.
- Suggested fix: Route the missing connection or check the ratsnest line.
- Components involved: J1, R2, S1, U1, U3, U5
- Example item: Zone [GND] on F.Cu and B.Cu, priority 1
- Example item: PTH pad S1 [GND] of J1
- Example item: Zone [GND] on F.Cu and B.Cu, priority 1
- Example item: PTH pad S1 [GND] of J1

### Power input not driven  [ERC, error, x6]
- Meaning: A power input pin is on a net with no power output or power flag, so KiCad cannot see it being powered.
- Suggested fix: Add a PWR_FLAG on the net or connect it to the regulator output; check the supply wiring.
- Components involved: PWR01, PWR013, U1, U3, U5
- Example item: Symbol #PWR01 Pin 1 [Power input, Line]
- Example item: Symbol U3 Pin 3 [VCC, Power input, Line]
- Example item: Symbol U5 Pin 2 [VIN, Power input, Line]

### Drill size out of range  [DRC, error, x12]
- Meaning: A drill diameter is outside what the fabricator allows.
- Suggested fix: Change the drill size to the allowed range.
- Components involved: U1
- Example item: PTH pad 39 [GND] of U1
- Example item: PTH pad 39 [GND] of U1
- Example item: PTH pad 39 [GND] of U1

### Pin not connected  [ERC, error, x1]
- Meaning: A component pin is not wired to anything and has no no-connect flag, so the circuit may be incomplete.
- Suggested fix: Wire the pin, or place a no-connect (X) flag on it if it is intentionally unused.
- Components involved: R232, U2
- Example item: Symbol U2 Pin 15 [R232, Input, Line]

### Input pin not driven  [ERC, error, x1]
- Meaning: An input pin is connected to a net that has no output driving it, so its level is undefined.
- Suggested fix: Connect the net to an output pin, a pull-up or pull-down, or a power source.
- Components involved: R232, U2
- Example item: Symbol U2 Pin 15 [R232, Input, Line]

### Dangling via  [DRC, error, x6]
- Meaning: A via is not connected to any track or zone.
- Suggested fix: Delete or connect the via.
- Components involved: A1, B12, C10, J1, R2, S1, U3
- Example item: Zone [GND] on F.Cu and B.Cu, priority 1
- Example item: Pad A1 [GND] of J1 on F.Cu
- Example item: Zone [GND] on F.Cu and B.Cu, priority 1
- Example item: Pad B12 [GND] of J1 on F.Cu
- Note: matched by text similarity (0.31), not an exact rule. Check manually.

### Conflicting pin types connected  [ERC, warning, x1]
- Meaning: Two pins that should not be wired together (for example two outputs) are on the same net.
- Suggested fix: Check the schematic for a wiring mistake or change the pin electrical type if the symbol is wrong.
- Components involved: C8, U5
- Example item: Symbol U5 Pin 7 [SS, Unspecified, Line]
- Example item: Symbol C8 Pin 1 [Passive, Line]

### Footprint type mismatch  [DRC, warning, x57]
- Meaning: The footprint's type attribute (SMD/through-hole) does not match its pads.
- Suggested fix: Set the footprint attribute correctly.
- Components involved: C10, C11, C12, C13, C14, C15, C16, C17, C18, C2, C3, C4
- Example item: Footprint R7
- Example item: Footprint C13
- Example item: Footprint D3
- Note: matched by text similarity (0.55), not an exact rule. Check manually.

### Footprint link problem  [ERC, warning, x2]
- Meaning: A symbol points to a footprint that cannot be found.
- Suggested fix: Assign a valid footprint or fix the footprint library table.
- Components involved: FL1, J2, TL003
- Example item: Symbol FL1 [ACT45B-510-2P-TL003]
- Example item: Symbol J2 [C-OBD-II-16M]

### Symbol differs from library  [ERC, warning, x9]
- Meaning: The symbol in the schematic differs from the library version.
- Suggested fix: Update the symbol from the library if the change was not intentional.
- Components involved: D1, D5, D6, D7, D8, D9, J1, Q1, Q2, SS8050
- Example item: Symbol J1 [USB_C_Receptacle_USB2.0_16P]
- Example item: Symbol Q1 [SS8050]
- Example item: Symbol Q2 [SS8050]

### Library symbol problem  [ERC, warning, x3]
- Meaning: A symbol cannot be found in the configured symbol libraries.
- Suggested fix: Fix the symbol library table or re-link the symbol.
- Components involved: FL1, J2, TL003, U5
- Example item: Symbol U5 [MP2338GTL-P]
- Example item: Symbol FL1 [ACT45B-510-2P-TL003]
- Example item: Symbol J2 [C-OBD-II-16M]

### Footprint type mismatch  [DRC, warning, x4]
- Meaning: The footprint's type attribute (SMD/through-hole) does not match its pads.
- Suggested fix: Set the footprint attribute correctly.
- Components involved: FL1, J2
- Example item: Footprint G***
- Example item: Footprint FL1
- Example item: Footprint J2
- Note: matched by text similarity (0.44), not an exact rule. Check manually.

### Dangling track  [DRC, warning, x1]
- Meaning: A track end is not connected to anything.
- Suggested fix: Delete or connect the stray track.
- Example item: Track [CAN_TX] on F.Cu, length 0.1000 mm

### Isolated copper island  [DRC, warning, x1]
- Meaning: A zone fill has a copper island not connected to its net.
- Suggested fix: Connect the island or remove isolated copper in the zone settings.
- Example item: Zone [GND] on F.Cu, priority 3

### Silkscreen near board edge  [DRC, warning, x2]
- Meaning: Silkscreen is too close to the board edge. Cosmetic.
- Suggested fix: Move the silkscreen inward.
- Components involved: U1
- Example item: Segment on Edge.Cuts
- Example item: Segment of U1 on F.Silkscreen
- Example item: Segment on Edge.Cuts
- Example item: Segment of U1 on F.Silkscreen

---
Generated by a read-only review script. It never edits your design. A human decides what to fix.
