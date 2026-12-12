# Record suppliers and see them in the BOM

You will: record who sells each bought-in part (servos, connectors, screws, tubes, foam), see supplier, part number, lead time and MOQ in the BOM, and get warnings where sourcing has gaps.

DroneCAD ships **no** suppliers, part numbers, prices or lead times. Purchasing enters them here; the app only shows what you recorded.

## Where

- **Sourcing** in the top bar: the directory.
- A design: **BOM** tab.

## Steps

1. Open **Sourcing**, tab **Suppliers**, type a name and a contact note, click **Add supplier**.
2. Tab **Items and records**: pick an item on the left (components, connectors, fasteners, materials, or type a free-text item such as foam sheet and click **Add item**).
3. **Add a record**: supplier, supplier part no., unit price **with a currency code** (EUR, USD ...; amounts are never converted), lead time in days, MOQ, status and a note. Leave a field empty when you do not know it: it stays empty.
4. Add more records for the same item as **alternates**. Use the arrows to order them and tick **Preferred** for the one to buy from first. The BOM shows the preferred record that is not blocked, else the first one that is not blocked.
5. **Status**: `approved`, `pending` (the default) or `blocked`.
6. Or fill many rows at once: **Import / export**, **Download XLSX** (an empty directory gives you the header row as a template), edit it, then **Check only** and **Import**. If any row is wrong nothing is imported and each problem is listed with its row, column and what to do.

## The BOM tab

Each bought-in part shows supplier, supplier P/N, unit price, lead time (days), MOQ, the number of alternates and the status. Parts you make have no supplier columns. Quantities are **per aircraft**: a part that is the same on both wings shows quantity 2; a part with a left and a right hand has its own line for the left side (part number ending in `-P`, "mirror image of" the right part, rule `WI-HAND-001`). **BOM CSV** and **BOM XLSX** download the same table. The manufacturing package adds `bom_aircraft.csv` and a **Per aircraft** sheet in `bom.xlsx` with the same per-aircraft list. The manufacturing package gets the same columns in `bom.csv` and `bom.xlsx` while the directory holds records.

**Sourcing findings** (all WARN, each with its rule id from `sourcing.yaml`):

- **no supplier recorded** (SRC-NSP-001)
- **single source**: only one record that is not blocked (SRC-SGL-001)
- **lead time over X days**, or no lead time recorded (SRC-LTM-001)
- **supplier not approved** (SRC-APR-001)
- **MOQ above the monthly need** (SRC-MOQ-001): needs aircraft per month; type it in the box or save it on the **Production** tab. Without a volume this check is skipped and the page says so.

The thresholds in `sourcing.yaml` are PLACEHOLDER examples until purchasing releases real ones. With an empty directory no sourcing finding is shown.

**Purchased parts cost** adds up the recorded unit prices only. Items without a price are listed as **no price recorded** and are not estimated. The production plan download (JSON or markdown) carries the same figure once a price exists.

## Errors

- `SOURCING_RULES_MISSING`: the active rule set has no `sourcing.yaml`; add it through the rule approval flow.
- `ITEM_UNKNOWN`: the component, connector, fastener or material is not in the rules; use another item or a free-text item.
- `PRICE_NEEDS_CURRENCY`: enter a 3-letter currency code with the price.
- `SUPPLIER_IN_USE`: delete the supplier's records first.
- `TOO_MANY_RECORDS`: the item already has the maximum number of alternates (SRC-DIR-001).
