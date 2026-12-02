# Plan production

You will: compare the ways each part can be made at your monthly volume, see estimated unit cost, tooling, takt time and assembly headcount, and save the assumptions with your name.

## Where

- A design: **Production** tab.
- A confirmed upload or assembly: project page, **Production plan**.

![The Production tab: volume and scenario buttons, key numbers, scenarios and the process comparison per part.](/guide/production.png)

## Steps

1. Type **Aircraft per month**, or click a scenario button (**1,000/mo**, **3,000/mo**, **5,000/mo** by default).
2. Leave **Preferred process** on **cheapest feasible**, or force one process for every part where it is feasible.
3. **Pull axis**: the mould opening direction used for draft and undercut checks. **auto** picks the axis with the least undercut.
4. Read the key numbers:
   - **Parts cost / aircraft**: an estimate range in EUR (hardware and overhead excluded).
   - **Tooling**: total tooling estimate and the number of tool sets.
   - **Takt**: minutes available per aircraft at this volume.
   - **Assembly**: people on all shifts, people on the line and assembly hours per aircraft.
5. **Scenarios**: the same numbers for each scenario volume, to see where cost and tooling jump.
6. **Process comparison per part**: one row per part with quantity, make / buy, the chosen process and its status, unit and tooling cost, and the ranking of processes. Click a row to open:
   - the measured geometry (size, wall thickness min / median / p90, flat plate or tube, pull axis, minimum draft, undercut area),
   - cost bars of every feasible process on one scale (★ = chosen; amber = feasible only with design changes),
   - per process: **feasible**, **needs changes** or **not feasible**, with the findings (rule id, location in mm and a fix),
   - **Break-even** between processes, and **Show in 3D**.
7. **Assembly**: joints found (bonded / joined and fastened), **Fixtures and jigs** with quantity in the loop, and **Mirror pairs** (one family tool can make both).
8. **Tooling and machines** per process.
9. Type your name and click **Save these assumptions**. The line next to it shows what is stored, by whom and when. Saving is append-only: earlier choices stay in the history.

Download **production_plan.md** or **production_plan.csv** with the buttons; the design package also contains the plan.

## How to read the numbers

- Costs are **estimates from rule values** (placeholder until your engineers set them): material price, cycle time, labour rate, scrap, amortised tooling. They are not quotes.
- "Needs changes" means the process works if the design is changed as the finding says (for example add draft or thicken a wall).
- Joints are **inferred** from parts that touch; the joining method is your decision (see [Work instructions](/guide/work-instructions)).

## What to check

- No part says **no feasible process**.
- The chosen process for each made part is the one your plant intends to use.
- Takt and headcount fit your line plan.

## If something goes wrong

| Problem | Fix |
|---|---|
| "Measuring parts and comparing processes..." for a long time | The first plan on a large assembly measures every distinct body; later runs are cached. The **Computing** banner shows the stage, the step "i of n" and the elapsed time (see [Troubleshooting](/guide/troubleshooting)). |
| `DFM_RULES_MISSING` | The rule set has no `dfm_processes.yaml`. Ask your rule administrator. |
| `TOO_MANY_PARTS` | Plan sub-assemblies as separate uploads. |
| A note says the design used older rules | The plan uses the active rules; regenerate the design to match. |

Limits: placeholder costs; joints inferred from touching boxes; ribs, bosses, gates and parting lines are not recognised here (see [Moulding](/guide/moulding)); one pull axis per part; thermoforming and die casting have no rule yet.
