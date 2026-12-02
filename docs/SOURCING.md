# Supplier data in the BOM (roadmap item 6)

DroneCAD holds **no** supplier, part number, price or lead time of its own. Purchasing fills a supplier directory in the app (or imports a CSV / XLSX); the BOM then shows exactly what was recorded and flags the gaps. Rule checks only: this is not a supplier qualification and not a quote.

## What is stored

- **Suppliers**: name (unique, case-insensitive) and a contact note.
- **Sourcing records**: one way to buy one bought-in item. Several records per item, ordered (1 = first choice, the rest are alternates): supplier, supplier part number, unit price, currency (a 3-letter text code, never converted), lead time in days, MOQ, preferred flag (at most one per item), status (`approved`, `pending`, `blocked`), note. Every value except the supplier is optional and stays empty until someone enters it.
- **Item keys**: `component:CMP-SRV-001` (a component rule id), `connector:CON-XT-001`, `fastener:m2_socket_8`, `material:<id>` (spar tubes, dowels, pushrods), `free:<any text>` (foam sheet, ...). Catalogue items are checked against the active rule set (`ITEM_UNKNOWN` otherwise); the component / connector short ids are accepted and stored as the rule id.

## Which record the BOM shows

The preferred record that is not blocked; else the first record (by order) that is not blocked; else, if everything is blocked, the first. The other records count as **alternates**.

## BOM

`GET /api/designs/{id}/bom?format=json|csv|xlsx&volume_per_month=` and the **BOM** tab of a design: the design parts with `make_buy`, `item_key`, `supplier`, `supplier_pn`, `unit_price`, `currency`, `lead_time_days`, `moq`, `alternates_count`, `sourcing_status`. Made parts have no sourcing columns. The same columns are added to `bom.csv` and `bom.xlsx` in the manufacturing package (plus a `Sourcing` sheet and `sourcing_findings.csv`) **only while the directory holds at least one record**; with an empty directory the package files are restored byte for byte, so an unused feature changes nothing. Released packages are frozen and are served as released.

## Findings (config/rules/sourcing.yaml, all WARN, each with its rule id)

| Check | Rule | When |
|---|---|---|
| `sourcing.no_supplier` | SRC-NSP-001 | a bought-in item has no record |
| `sourcing.single_source` | SRC-SGL-001 | exactly one record that is not blocked |
| `sourcing.lead_time` | SRC-LTM-001 | chosen record's lead time over `lead_time_warn_days`, or none recorded (`warn_when_missing`) |
| `sourcing.approval` | SRC-APR-001 | chosen record is `pending` or `blocked` |
| `sourcing.moq` | SRC-MOQ-001 | chosen MOQ above quantity per aircraft x planned aircraft per month x `moq_to_monthly_need_ratio` |

The planned volume is the design's stored production assumption (`volume_per_month`), or the `volume_per_month` query value. Without either the MOQ finding is **skipped and the response says so** (a note). Findings are evaluated only when the directory is in use. Thresholds are PLACEHOLDER examples until purchasing releases them; a rule set without `sourcing.yaml` answers `SOURCING_RULES_MISSING` (409).

## Cost

`purchased_cost` (BOM) and `purchased_parts_cost` (production plan JSON / markdown) are the sum of **recorded** unit prices of the chosen records x BOM quantity, per currency. Items without a price are listed as **no price recorded** and are not estimated. The production plan gets the extra key only when at least one price exists; none of its existing numbers change.

## Directory import / export

`GET /api/sourcing/export?format=csv|xlsx` and `POST /api/sourcing/import` (multipart: `file`, `mode` = `merge` | `replace_all`, `dry_run`). Columns: `item_key, rank, supplier, supplier_pn, unit_price, currency, lead_time_days, moq, preferred, status, record_note, supplier_contact` (the XLSX also has a `Suppliers` sheet). Import is all-or-nothing: any invalid row means nothing changes and the 422 lists every problem as `{row, column, code, message, hint}` (e.g. `ITEM_UNKNOWN`, `PRICE_INVALID`, `PRICE_NEEDS_CURRENCY`, `CURRENCY_INVALID`, `LEAD_TIME_INVALID`, `MOQ_INVALID`, `STATUS_INVALID`, `PREFERRED_CONFLICT`, `DUPLICATE_ROW`, `TOO_MANY_RECORDS`). `merge` updates records with the same item + supplier + part number and adds the rest; `replace_all` deletes all records first (suppliers stay).

## Permissions

Reading needs `view`, the export download `export`, any write `generate_design` (there is no separate purchasing permission yet). Every write is audited (who, when) and stored with `updated_by`.
