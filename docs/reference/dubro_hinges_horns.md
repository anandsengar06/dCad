# DU-BRO hinges and control horns - published specifications

**Source:** the manufacturer's public product pages, https://www.dubro.com/collections/hinges and /collections/control-horns-1
(product handles listed per row), read on 2026-12-16. Numbers are copied as published, inches converted to mm where the page gives both.

**What this is NOT:** DU-BRO publishes dimensions, weights, screw/bolt sizes and the aircraft size each part is recommended for.
It does **not** publish load ratings, hinge-line strength, pin shear strength or fatigue data on these pages. So there is **no strength
number here**, and none may be derived or guessed. Every strength-related rule value in DroneCAD that uses these parts stays PLACEHOLDER
until the owner supplies a tested figure (own pull test, or DU-BRO's written data). Part numbers are the SKU shown on the page; prices are
list prices on the date above and are for orientation only (they are not used by the app).

## Hinges

| SKU | Name (handle) | Size (W x L x T) | Pin | Weight | Pack | Notes |
|---|---|---|---|---|---|---|
| 257 | Heavy Duty Nylon Hinge (`heavy-duty-nylon-hinges`) | 19 mm x 35 mm x 1 mm (3/4" x 1-3/8" x .040") | removable 1.2 mm (3/64") cotter pin | 1 g each | 15 | for large / giant-scale and aerobatic aircraft; glue with CA or epoxy |
| 116 / 117 | Nylon Hinge, Standard (`nylon-hinges`) | 16 mm x 28 mm (5/8" x 1-1/8") | locked-in pin | 0.5 g each | 6 / 15 | medium to large aircraft; six glue holes each side |
| 118 / 119 | Nylon Hinge, Small/Mini (`nylon-hinges`) | 11 mm x 28 mm (7/16" x 1-1/8") | locked-in pin | 0.2 g each | 6 / 15 | small aircraft; six glue holes each side |
| 937 | Micro E/Z Hinge (`micro-e-z-hinge`) | length 32.5 mm (1-9/32") as published | metal pivot pin | 0.18 g each | 15 | micro / park flyer; multiple connecting arms. Note: the page also prints "7.14375 mm" for the same length, which does not match 1-9/32" (= 32.5 mm); treat the length as UNCONFIRMED until measured |

## Control horns

| SKU | Name (handle) | Size | Fixing | Weight | Pack | Recommended for |
|---|---|---|---|---|---|---|
| 107 | 1/2A Control Horn (`1-2-a-control-horns`) | 3/4" (19 mm) long | 2-56 x 3/8" screws, self-threading nut plates | 1.5 g per set | 2 sets | 1/2A models |
| 237 | T-Style Nylon Horn (`t-style-nylon-control-horns`) | 1-1/8" (28.6 mm) long, 5 positions | 2-56 x 5/8" screws, nut plates | 2.5 g per set | 2 sets | small to medium |
| 105 | Nylon Horn, Left/Right (`nylon-control-horns-1-left-1-right`) | 1-1/8" (28.6 mm) long, 4 positions | 2-56 x 5/8" screws, nut plates | 2 g each side | 1 L + 1 R | small to larger sport |
| 716 | Super Strength T-Style Horn (`super-strength-t-style-control-horn`) | 30 mm (1-1/8") long, 5 positions, back plate | 2-56 x 1/2" socket head cap screws | not stated | 2 | heavier-duty T horn |
| 366 | Large Scale T-Style Horn (`large-scale-t-style-control-horns`) | 35 mm (1-3/8") tall, 4 positions, 4 mounting holes, back plate | 4-40 x 1" socket head cap screws (4 per set) | 9.5 g per set | 2 sets | large scale |
| 493 | Adjustable Horn (`adjustable-control-horns`) | height adjustable on a 38.1 mm (1-1/2") 5-40 bolt | 5-40 bolt | not stated | 2 | .60 size and smaller |
| 867 | Heavy Duty Horn .40-.91 (`heavy-duty-control-horn-for-40-91`) | 19.05 mm (3/4") horn length | 6-32 x 38.1 mm (1-1/2") socket head bolt; for 2-56 rods | 5.5 g per assembly | 2 | .40 to .91 size |
| 866 | Heavy Duty Horn System .91+ (`heavy-duty-control-horn-system`) | horn length 29.37 mm (1-5/32") | 8-32 x 2" socket head bolt; clevis for 4-40 rod | 13.5 g per assembly | 2 | .91 size and larger |
| 912 / 913 | HD Adjustable Horn, self-aligning (`hd-adjustable-control-horn`) | not stated on the page | self-aligns to 90 degrees on angled or tapered surfaces (US pat. 7,040,571) | 8.5 g (#912 .40-.90) / 15 g (#913 .91+) | per assembly | .40-.90 / .91+ |
| 880 / 882 | HD Dual Horn System (`heavy-duty-dual-control-horn-system`) | aluminium dual horns on a steel shaft: 6-32 shaft (#880) / 8-32 shaft (#882) | Kwik-links for 2-56 (#880) / 4-40 (#882) rods | 6.5 g (#880) / 11.5 g (#882) | per assembly | .40-.90 / .91 and larger |
| 3352 | Heavy Duty Dual Horn (`heavy-duty-dual-control-horn`) | 25.4 x 25.4 mm support plate; base to pivot centre 25.4 mm high, 12.7 mm outward | socket head bolts; 4-40 swivel ball link | 13 g per assembly | 2 | elevators, rudders, large ailerons |
| 3353 | Heavy Duty XL Dual Horn (`heavy-duty-xl-dual-control-horn`) | 25.4 mm square plate; base to pivot centre 15.875 mm outward | 4-40 x 25.4 mm socket head bolts; 4-40 swivel ball link | 14.5 g per assembly | 2 | giant scale, IMAC, 3D |

## Linkage parts mentioned on the same site (sizes only; not read in detail)
Kwik-Links, E/Z Connectors, ball links (2-56, 4-40 and larger), Square-Lok connectors and clevises are sold in 2-56 and 4-40 rod sizes;
see https://www.dubro.com/collections/control-linkage.

## How DroneCAD may use this
- As the **purchased-part catalogue** for hinges and horns (sizes, fixing sizes, mass, SKU) when a design uses a DU-BRO part
  instead of a printed one. The part is listed in the BOM as purchased with its SKU.
- Nylon hinges are made to be glued into saw slots in balsa/foam wings. In EPP they need a slot and CA/epoxy compatible with EPP
  (many adhesives dissolve EPP's neighbours, not EPP itself, but the adhesive choice is the owner's to specify - not guessed here).
- Aircraft "size" classes on the pages (.40, .91, giant scale) are glow-engine sizes, not UAV masses. They are NOT a basis for a rule
  limit on a 5-35 kg UAV. Mapping a part to a UAV size needs the owner's own test data.
