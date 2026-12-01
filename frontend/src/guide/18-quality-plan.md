# Build the inspection and quality plan

You will: get the key characteristics to inspect with their tolerances and gauges, the tolerance stack-ups at each interface, the sampling plan for your volume, the QC checkpoints and the first-article inspection (FAI) form.

## Where

- A design: **Quality** tab.
- A confirmed upload or assembly: project page, **Quality plan**.

![The Quality tab: volume, downloads, key numbers and the key characteristics table.](/guide/quality.png)

## Steps

1. Set **Aircraft per month** (or a volume button). The sampling plan depends on it.
2. Read the key numbers: **Characteristics** (critical, major, minor), **Stack-ups** (PASS / WARN / FAIL), **QC checkpoints**, **SPC** (characteristics on X-bar / R charts).
3. **Findings**: problems first, for example a tolerance the chosen process cannot hold (marked **secondary op**) or a characteristic with no gauge.
4. **Key characteristics**: filter **all / critical / major / minor**, or search by part, characteristic or QC id. Each row shows the part, nominal, limits (or **no tol.**), the production gauge with the **10:1** or **4:1** accuracy rule (**no gauge** in red), the checkpoint and the rule. Change a row's **Class** if your engineers classify it differently.
5. **Tolerance stack-ups**: one row per interface (for example hinge gap, pin in socket, hatch fit). **Worst case** adds all tolerances; **RSS** is the statistical (root sum of squares) range. The bar shows the functional limits (red), worst case (amber), RSS (green) and nominal. Click a row to see each contributor, its share of the RSS and a suggested fix.
6. **Sampling plan by volume**: lot size and, for critical / major / minor, **100 %** or a sample size with accept / reject numbers, and the in-process frequency. The table is ISO 2859-1 / Z1.4-like data stored as placeholder rules: verify it against your licensed standard.
7. **Class plans**: final inspection, SPC chart, Cpk target and the maximum gauge R&R per class.
8. **QC checkpoints**: ids `QC-<station>-<nn>` used by the work instructions, with station, class, characteristics and frequency.
9. **Incoming inspection** (purchased parts and materials) and **Tooling checks** (wear check interval per tool), plus the FAI triggers.
10. Type your name and a note, tick **plan accepted for production** when ready, and click **Save choices** (it shows how many class changes are pending). Stored choices show who saved them and when.

## Downloads

| Button | What it is |
|---|---|
| **inspection_plan.md** | The full plan as a document |
| **control_plan.csv** | Control plan: characteristic, method, gauge, frequency, reaction plan |
| **characteristics.csv** | Every characteristic (the table shows the first 300) |
| **FAI form (print)** | A first-article inspection form that opens in a new tab, ready to print and fill in by hand |
| **fai_form.md** | The same form as Markdown |

## Limits

Uploads have no generated features, so no hole stacks (interfaces come from touching parts); stacks are one-dimensional; no GD&T frames; single sampling, normal inspection only; gauge R&R items are reminders, not a measurement-system study.

## What to check

- No characteristic with **no tol.** or **no gauge** that matters to function.
- Stack-ups: no FAIL; WARN understood.
- Sampling: the lot size matches how you will release lots.

## If something goes wrong

| Code | Fix |
|---|---|
| `QUALITY_RULES_MISSING` | The rule set has no `quality.yaml`. |
| `AQL_NOT_IN_TABLE`, `LOT_TOO_LARGE`, `SAMPLING_TABLE_GAP` | The sampling table in the rules does not cover this case; ask your quality engineer to extend it. |
| `BAD_CHECKPOINT_ID` | A checkpoint id does not follow `QC-<station>-<nn>`; check the work-instruction rules. |
