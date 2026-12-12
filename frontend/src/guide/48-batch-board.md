# Batch status board: every part on one page

You will: see every part of your made designs on one page, with how it is made, its material, where it stands, how many you need per month and how many aircraft are built, and download the list as a spreadsheet.

## What it shows

Open **Batch board** in the top bar (Simple and Advanced). One line per part:

| Column | What it says | Where the value comes from |
|---|---|---|
| **Part** | Part number, name, project, file and design version | The made design (its parts list) |
| **Process** | 3D print, EPP mould, Injection mould, Composite, Bought, or Made in-house (plate cut, machined, foam cut, vacuum cast ...) | The process stored with the part; for a whole-airframe Make, the technique you confirmed per body |
| **Material** | The material id | The material assigned to the part |
| **Status** | Not made yet, Being made, Failed, Made (not released), Released | The design version and its release |
| **Per month** | Parts needed per month | The project's [monthly quantity](/guide/monthly-quantity) times the quantity per aircraft (a part that is the same on both wings counts twice; a left / right part has its own row for the left side, `-P`) |
| **Checks** | Number of rule-check FAIL and WARN for the part | The design's own rule checks |
| **Mould** | Mould pack ready, or needs attention (n), for moulded parts | The last [mould check](/guide/moulding) of this version |
| **Built** | Aircraft or batches started on the shop floor, and how many are complete | The [shop-floor](/guide/work-instructions#shop-floor-mode) ticks |

Which version is shown: the newest **released** version of each file, because that is what production builds. If there is none, the newest made version. When a newer version exists, the line says so (for example *Newer version v4 is being made*). Files that are confirmed but not made yet are listed as **Not made yet**.

The board is **read-only**. Opening it, filtering it or downloading it changes nothing: no design, no tick, no choice.

> **Note:** Rule-checked is not structural analysis, not airworthiness. Rule values stay PLACEHOLDER until engineers release real ones.

## Find parts

- **Search**: type a part number, a name or a material. The list updates as you type.
- **Process** and **Status**: pick one to show only those parts. The number after each choice is how many parts have it. **Needs attention** shows parts with a FAIL, a failed Make or a mould pack that needs attention.
- **Sort by**: project and part number (the default), name, process, status, most per month first, or most problems first.
- **Clear filters** shows everything again. The filters are in the page address, so you can bookmark a filtered board or send the link.

On a phone or a small tablet every part is a card with the same lines.

## "Not set" and "Not checked yet"

DroneCAD never fills in a value it does not have. Hold the mouse over the grey text (or read the list under the board) for the reason:

- **Material: not set**: no material is assigned to the part. Assign one on the Materials step of the upload.
- **Per month: not set**: the project has no monthly quantity. Type it in **How many per month?** For a part that is not made yet, the quantity per aircraft comes from the made design.
- **Mould: Not checked yet**: the mould check has not been run for this version. Open the design's Moulding tab, or make the production pack, once. The board does not run the check itself because it can take tens of seconds per design.
- **Built: complete: not checked yet**: open the shop-floor page of the design once, so the board knows how many steps a complete aircraft has.

## Download the list

**Download CSV** saves exactly what you see (the same filters and order) as `batch_status_board.csv`, one row per part, with the rule ids and the word *not set* where a value is missing. The last line repeats the rule-checked note.

## Details for engineers (Advanced)

Advanced mode adds the **quantity per aircraft**, the process detail with the technique rule id, the material rule id, the monthly quantity rule (`QTY-INP-001`), and the rule ids of every FAIL / WARN and of the mould pack issues (`MLD-PACK-001` and the moulding rules).

The API is `GET /api/board` with the same filters (`project_id`, `process`, `status`, `q`, `sort`) and `format=csv`.

| Code | Fix |
|---|---|
| `BOARD_PROJECT_NOT_FOUND` | The project was moved to the trash or deleted: pick another one or show all projects. |
| `BOARD_BAD_PROCESS`, `BOARD_BAD_STATUS`, `BOARD_BAD_SORT` | The address has a filter value the board does not know: press **Clear filters**. |
| `BOARD_SEARCH_TOO_LONG` | Search for a part number or a few words (at most 200 characters). |
