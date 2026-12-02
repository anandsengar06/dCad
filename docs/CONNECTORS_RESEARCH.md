# Connectors and swap interfaces for 5-35 kg UAV batteries and payloads: research

Status: research document, 2026-12-02, branch `changereq`. Documents only. Companion to `docs/CHANGE_REQUESTS_RESEARCH.md` and `docs/CHANGE_REQUESTS_PLAN.md`.

**Standing warning.** This is a menu of options for the company's engineers to confirm. It is **not** a design rule, not a derating analysis and not an airworthiness statement. DroneCAD only keeps connector geometry and metadata and checks fit; it does not analyse current, heat, arcing, EMI, vibration or ingress (those are flags).

## 0. User facts taken as requirements (given by the user)

* UAVs: 5 kg to 35 kg class. Payloads: 200 g to 5 kg depending on UAV class and requirement.
* Batteries are mostly swappable in the field (hot swap / quick swap).
* Connectors in use today: XT60, XT90, spring-loaded (pogo-style) connectors, Molex connectors, "etc".
* New parts (swappable payload hub, battery bays) are printed in-house first to prove fit and assembly before EPP or other production parts (see the plan, section "Print-first prototyping").

## 1. How this research was done, and its limit (read first)

* Method: web search only. **Page fetching was blocked in this session** (every host failed to resolve: Molex, TME, a university-hosted Amass sheet). So **no datasheet PDF was opened by me**. Every number below comes from search-result summaries that quote a manufacturer or distributor page, or from retailer listings. Nothing was invented; where sources conflict the conflict is shown.
* Evidence labels: **[MFR]** the result quoted a manufacturer document (Molex, TE, JST, Anderson, Mill-Max, Samtec, Amass spec-sheet copy) or its distributor copy; **[DIST]** distributor or retailer page; **[RETAIL]** shop listing (marketing, weakest); **[UNVERIFIED]** not found. None is "[verified by me against the PDF]". The proposed data model therefore carries `verified: false` for every number until an engineer opens the datasheet.
* Dimensions: for hobby-grade connectors (XT, EC, Deans, AS, QS) **no manufacturer drawing was found** with housing L x W x H or panel cutouts. The results said so explicitly for XT60/XT90 (a forum states no dimensional drawings are available). Dimensions in the table are therefore mostly **not available**; the engineers must measure the real part or get the Amass drawing for the exact part number, and the app must take the footprint from a measured/drawing source.
* Counterfeits: the XT family and AS/QS families are widely copied; everything below assumes **genuine** parts from an authorised supplier.

## 2. Battery power connectors

All current figures are as found; "cont." = continuous, "peak" = momentary/burst as stated by the source. Contact resistance, mating cycles and mass only where a source gave them.

| Family | Current (cont. / peak) and source | Voltage | Contact resistance | Mating cycles | Mass | Locking / anti-spark / blind-mate | Notes and caveats |
|---|---|---|---|---|---|---|---|
| XT60 (Amass) | **30 A cont. / 60 A momentary** in an Amass spec-sheet copy [MFR, secondary host: https://mrsdprojects.ri.cmu.edu/2025teamb/wp-content/uploads/sites/84/2025/05/xt60.pdf]; retail listings say 60 A "extended" and burst 80 A [RETAIL: https://hobbyking.com/en_us/genuine-xt60-nylon-connectors-male-female-5-pairs.html, https://zbotic.in/?p=598534]; the same retail source suggests 40-50 A practical | 500 V DC [MFR copy] | 0.55 mOhm (XT60-M) [MFR copy] | 1000 cycles shown in a distributor table, column meaning inferred [DIST: https://www.tme.com/us/en-us/landing/22484/amass-dc-power-connectors/] | male ~3.8 g, female ~3.1 g [RETAIL: https://hobbyking.com/xt60-genuine-black-male-connector-5pcs.html] | friction fit, no lock; no anti-spark in plain XT60; not blind-mate (loose, needs hand) | **The 30 A vs 60 A conflict is the derating caveat**: the only spec-sheet number is the lower one. Counterfeits have thinner contacts, higher resistance, plastic that melts [RETAIL: https://robu.in/why-the-price-of-xt60-connectors-matters/]. Arcing at hot plug. Likely marginal for 5-35 kg packs (see section 3) |
| XT90 (Amass) | no manufacturer current rating found; retail "90 A+ extended without >80 C" [RETAIL: https://hobbyking.com/en_us/xt90-s-anti-spark-connector-2pairs-bag.html]; a TME listing for XT90S-F gives **40 A** (listing basis unclear) [DIST: https://www.tme.eu/lv/details/xt90s-f/savienojumi-dc/amass/] | 500 V (TME, XT90S) | ~0.30 mOhm (distributor summary of Amass; XT30 0.70) [DIST: https://www.tme.com/us/en-us/landing/22484/amass-dc-power-connectors/] | 1000 (inferred, as above) | ~7-8 g per half [RETAIL: https://flipsky.net/products/xt60-xt90, https://hobbyking.com/nylon-xt90-connectors-male-5-pcs-bag-black-1.html] | friction fit; anti-spark only in XT90-S variant | Rating is **unresolved**: 40 A vs 90 A. Treat as "needs the Amass datasheet for the exact part number" |
| XT90-S (anti-spark) | as XT90; TME lists 40 A, 500 V, -20 to 120 C [DIST: tme.eu link above]; retail 90 A+ | 500 V | n/a | n/a | n/a | **anti-spark integrated** (precharge by a built-in resistive path; the mechanism is not described in the sources I found, so unconfirmed); compatible with XT90 [RETAIL: https://www.getfpv.com/commercial-industry-drones/cinematography-drones/accessories/amass-anti-spark-xt90-s-connector-2-pair.html]; not blind-mate | Anti-spark limits the plug-in spark, it does not make the connector hot-swap-safe at load. Only the pre-charge side (power-in with capacitors) benefits |
| XT150 | 150 A cont. / 250 A peak [RETAIL: https://www.flyingtech.co.uk//cables-connectors/amass-xt150-6mm-gold-bullet-connector-red-black]; "over 150 A extended, <80 C" [RETAIL: https://hobbyking.com/en_us/xt150-connectors-w-6mm-gold-connectors-red-black-5pairs-bag.html] | n/a found | n/a | n/a | n/a | 6 mm bullets in a housing; no anti-spark | Manufacturer figure not found |
| AS150 / AS150U (anti-spark) | sources disagree: 150 A cont. / 200 A peak [RETAIL: https://www.getfpv.com/amass-as150-7mm-gold-plated-anti-spark-power-connector.html] **vs** 60 A long-time / 90 A instantaneous [RETAIL: https://pro.maplin.co.uk/products/red-male-as150-gold-bullet-connector-amass] | 500 VDC (one listing) | n/a | 1000 (inferred) [DIST table] | n/a | 7 mm gold bullets, nylon housing, **anti-spark** (resistor/pin variant); AS150U is a separate variant (not researched) | Rating conflict 60 A vs 150 A is big; verify from Amass |
| QS8 / QS8-S (anti-spark) | "110 A constant / 300 A peak" (ProTek/Core-RC style) [RETAIL: https://rccarshop.co.uk/CR839-QS8-CONNECTORS-MALE-and-FEMALE-PAIR]; others 130-200 A | 450 V or 600 V (listings disagree) | n/a | n/a | set ~41 g (male + female) [RETAIL] | 8 mm bullet; the -S variant is **anti-spark**; pair ~70 mm long, ~29.5 mm wide [RETAIL] | Several makers; datasheet depends on the brand. The common high-voltage large-UAV choice, not verified |
| EC5 | 120 A "rated" (10 AWG) [RETAIL: https://www.adrenalinercracing.com/products/e-flite-ec5-male-female-connector]; HobbyKing 50 A rated / 100 A instantaneous; Altronics "60 A 600 V EC5 style" says 120 A claims are overstated [DIST: https://www.altronics.com.au/product/p7823-60a-600v-ec5-style-high-current-dc-connector] | 600 V (Altronics) | n/a | n/a | n/a | 5 mm bullets in a housing; no anti-spark | Conflicting; treat 60 A as the conservative published number |
| Deans / T-plug | budget 30 A; generic 50 A; Amass/RS-PRO Deans-type 25 A cont./50 A momentary; genuine Deans Ultra "60 A cont., 75 A burst" (reviewer) [RETAIL/DIST: https://littlebirdelectronics.com.au/products/deans-connector-m-f-pair, https://shop.pimoroni.com/products/t-connector-male-female-pair] | n/a | n/a | n/a | n/a | friction; no anti-spark | Sub-scale for this weight class except as legacy |
| Anderson Powerpole PP45 | **45 A** UL (older sheet 40 A), 600 V AC/DC, -20..105 C [MFR: Anderson PP45 datasheet REV05 via https://datasheet.eeworld.com.cn/view/6386493.html] | 600 V | n/a | n/a | n/a | genderless, snap-together pairs, no lock; no anti-spark | Genderless is nice for packs; not blind-mate |
| Anderson SB50 | 50 A, 600 V DC; UL table also shows "wire to wire UL1977 6 AWG 120 A" [DIST: https://makerselectronics.com/ar/product/sb50-sb-series-50-amp-powerpole-kit/ and the chipdip PDF in search results] | 600 V | n/a | n/a | n/a | genderless housing, latch-by-friction, no anti-spark | Rating basis differs by table (50 A vs 120 A): check Anderson's own sheet |
| Bullet connectors (3.5-8 mm) | depend on size; no authoritative table found | n/a | n/a | n/a | n/a | no housing, no lock | Not recommended as a swappable battery interface (exposed contacts, no keying) |
| Spring-loaded / pogo contacts (power) | per contact: Mill-Max 3 mm stroke family ~2 A cont./3 A peak; a Mill-Max small high-current pin "suitable for 8 A"; a power pin **9 A cont. at 10 C rise (free air)**; highest discrete pin 13 A (10.4 A at 20 % derating); Same Sky CPG 7-25 A [MFR: https://www.mouser.com/new/mill-max/millmax085/, https://mill-max.com/engineering-notebooks/spring-loaded-pogo-pins-connectors/faqs, https://www.digikey.ca/en/product-highlight/s/same-sky/cpg-series-high-current-pogo-pins] | by insulator, not pin | n/a | 100,000 to 1,000,000 cycles at recommended mid-stroke [MFR Mill-Max FAQ] | n/a | **blind-mate by design** (docking, quick connects); alignment depends on the block; no anti-spark unless added in the BMS | Current is per pin, so a 50-100 A pack path needs many pins in parallel or a custom block; no standard 100 A pogo block was found. Vibration, contact resistance under vibration and arcing are engineer-owned flags |

**What to keep in mind for the app (not analysed here):** bullets and XT families are friction connectors that need hand alignment and have no latch; a field hot swap normally also needs reverse-polarity protection and a pre-charge path, which is a power-electronics decision, not a connector catalogue field. XT90-S, AS150 and QS8-S are the "anti-spark" members the user asked about.

### 2.1 Illustrative current orders of magnitude (ILLUSTRATIVE, NOT A DESIGN RULE)

Assumptions (mine, stated so they can be rejected): multirotor-style hover specific power 100 to 200 W per kg all-up; nominal 3.7 V per LiPo cell, so 6S = 22.2 V, 12S = 44.4 V, 14S = 51.8 V; fixed-wing cruise draws much less than hover; peak (climb, gust, motor-out) assumed 1.5 to 2 times hover; no ESC or wiring losses.

| Case | Hover power | Current at the pack |
|---|---|---|
| 5 kg, 6S | 0.5 to 1.0 kW | about 23 to 45 A |
| 15 kg, 12S | 1.5 to 3.0 kW | about 34 to 68 A |
| 35 kg, 14S | 3.5 to 7.0 kW | about 68 to 135 A |

Peaks of 1.5-2 times those values reach roughly 40-90 A at the small end and 100-270 A at the large end. Reading: the **small end (5 kg) sits at the XT60/XT90 conversation**, the **large end sits above what XT90 is credibly rated for** and in the territory of XT150 / AS150 / QS8 class connectors or a purpose-built blind-mate block. The real number must come from the company's power-system data (propulsion test data or flight logs), not this table.

## 3. Payload power, data and signal connectors

Payload needs to cover: power (for 0.2-5 kg payloads, a few watts for a camera up to tens of watts for gimbals/LiDAR; **not sourced, depends on payload**), CAN/UART, Ethernet (for IP cameras/LiDAR) and PWM/GPIO. Suggested split (engineers' choice): **one power connector** (own housing, own keying) and **one data connector** (own housing), so a power connector failure or hot plug cannot damage signal pins and polarity cannot be mixed up. Ethernet is the exception: it needs a connector that supports the cable category.

| Family | Rating (as found) and source | Size / pitch | Locking, sealing | Notes |
|---|---|---|---|---|
| Molex Micro-Fit 3.0 | 8.5 A max at 3.00 mm pitch [MFR: https://www.digikey.at/htmldatasheets/production/1626160/0/0/1/0430300007.html] | 3.00 mm | friction + latch | Molex maxima are fully loaded, 30 C rise; derating by circuit count / temperature / wire needed [MFR] |
| Molex Mini-Fit Jr. (5557) | 9 A smallest circuit / 6 A largest circuit (TTI); 13 A per circuit only with HCS terminal and 16 AWG [DIST/MFR: https://www.tti.com/content/ttiinc/en/manufacturers/molex/products/molex-power-family-page.html] | 4.20 mm (family; pitch not in the result) | latch | Common for payload power; the two numbers are not interchangeable |
| Molex Mini-Fit Sr. | up to 50 A per circuit [MFR/DIST: https://www.mouser.in/en/new/molex/molex-minifit-sr-connectors/] | 10.00 mm (not in result; verify) | latch | Possible battery-side or heavy payload power, outside the "payload up to 5 kg" need |
| Molex Nano-Fit | 8 A at 2.5 mm (one distributor) vs 3.0 A (Avnet) [DIST: https://www.digikey.com/en/product-highlight/m/molex/power-connectors] | 2.50 mm | latch | **conflicting**: do not use a number without the 105309 sheet |
| Molex MX150 | up to 22 A, 1.50 to 5.00 mm pitch [DIST: Molex wire-to-wire page via search] | 1.5-5.0 mm | sealed family (sealing grade not in the result) | sealed sub-family; verify |
| Molex CLIK-Mate | 1.0 A on one housing (50 V); rated-current table 2.0-2.5 A by AWG/circuits; "up to 4 A" family [MFR: https://www.molex.com/en-us/products/connectors/wire-to-board-connectors/clik-mate-connectors] | 1.25 / 1.50 / 2.00 mm | positive latch | Signal/low-power |
| Molex PicoBlade | up to 1.0 A at 1.25 mm [DIST: Molex wire-to-wire page] | 1.25 mm | friction | Same footprint class as JST GH |
| Molex Pico-Lock, Micro-Lock Plus | **no rating found** [UNVERIFIED] | n/a | locking | read the Molex product specs |
| JST GH | 1.0 A (AWG 26), 50 V AC/DC, contact resistance 30 mOhm max initial (50 mOhm after tests), -25 to 85 C [MFR: https://www.mouser.com/datasheet/2/564/eGH-3476810.pdf] | 1.25 mm | friction (GH has a lock-tab variant: not verified) | Mating cycles not found. Flight-controller class signal connector (use on FC boards **not verified in this session**) |
| JST SH | not found [UNVERIFIED] | 1.0 mm | | |
| Deutsch DT / DTM / DTP (TE) | DT 13 A per contact (size 16), DTM 7.5 A per contact (size 20), DTP 25 A per contact (size 12), at 125 C, "all contacts" basis [MFR/DIST: https://www.digikey.at/de/htmldatasheets/production/1103152/0/0/1/dt-series.html, https://www.mouser.in/en/new/te-connectivity/te-deutsch-dtm-connectors/] | housing sizes not in result | positive lock, sealed; IP67 to IP6K9K for DTM per TE/Mouser | Rugged, heavy compared with micro connectors; **mass and footprint not found** |
| TE AMPSEAL 16 | up to 13 A/circuit; per-wire table: single circuit 16 A (14 AWG), 10 A (18 AWG), 7 A (20 AWG); all circuits energised 9/6/5 A; 250 V DC; -40..125 C; IP67, IP68/IP6K9K with backshell [MFR: https://www.te.com/en/products/connectors/automotive-connectors/intersection/ampseal-16-connectors.html] | housing sizes not in result | latch, sealed | Good IP, but 35 mm-class spacing |
| TE Superseal 1.5 | up to 14 A at 80 C, 0.35-2.5 mm2 wire [DIST: Mouser listing via https://www.te.com/en/products/connectors/automotive-connectors/intersection/amp-superseal-1-5.html] | 1.5 mm terminal | latch, IP67 | Distributor figure only |
| M8 circular (A-coded) | 4 A/pin for 4-5 pin, 2 A/pin for 8-12 pin [MFR: TE M8/M12 overview https://www.ttiasia.com/content/ttiasia/en/manufacturers/te-connectivity/products/te-connectivity-m8-m12-connector-systems.html] | 8 mm thread | screw-lock, IP67 | Screw-lock is slow for a quick swap |
| M12 X-coded (Ethernet 10 Gbit) | 0.5 A per contact (most sheets); one Molex sheet 6.0 A power and 0.5 A signal, another 1.0 A [MFR: https://www.mouser.com/datasheet/2/57/M12_XCode_Connectors_Data_Sheet-1928542.pdf] | 12 mm thread | screw-lock, IP67 | Data only; not a power path |
| RJ45 (plain) | n/a | n/a | latch clip; no sealing | Fragile in vibration; use a locking/rugged RJ45 or M12 for Ethernet (**engineer choice, not sourced**) |
| USB-C | not suited to sustained vibration in standard form; Fischer ruggedised USB-C with ratchet locking quoted 37.8 Grms random vibration and 300 g shock (vendor) [MFR: https://fischerconnectors.com/en/news-blog/fischer-ultimate-usb-c-ratchet] | | | Use only a locking/rugged variant, or as a service port |
| Samtec / board-to-board blind mate | float 0.50 mm (X) and 0.20 mm (Y) on high-speed floating connectors; GPSO guide-post standoffs accept 0.035 inch (0.89 mm) initial misalignment [MFR: https://www.samtec.com/rugged-power/board-to-board/floating/, https://www.samtec.com/products/gpso] | stack 4-30 mm | guide posts | Guide-pin alignment is coarse, float absorbs the rest, and stacked tolerance study is advised [Samtec/independent guidance in the same search] |
| Pogo / spring-loaded payload dock | see section 2 (per pin 2-13 A depending on pin) and Mill-Max docs | by design | by design | Blind mate. Freefly Smart Dovetail uses a different, JST-ZPD 26-pin, see section 4 |

Reference payload-bay example with real numbers: the **Freefly Astro payload port** is rated 18 to 25.2 V DC with 4.5 A continuous (overcurrent about 5 A), uses a JST-ZPD 26-pin connector (mating ZPDR-26V-S), has power, Ethernet, serial and USB pins (not all ZPD pins implemented), and **the aircraft must be powered off before attaching or removing a Smart Dovetail payload** [MFR/documentation: https://docs.freeflysystems.com/astro/other-user-manuals/ecosystem/development-tools/payload-mounting-interfaces, https://docs.freeflysystems.com/astro/other-user-manuals/ecosystem/development-tools/electrical-interfaces]. The interface implements the Pixhawk Payload Bus (see the earlier research, section 4). Pin-level CAN assignments were **not retrieved**.

**Flags only (no analysis):** vibration (locking, strain relief, wire mass); ingress (IP rating for the family, plus the mounting seal); EMI/shielding for Ethernet and CAN; hot-plug on payload power (inrush, polarity); connector mass and its CG effect; counterfeit risk on the power families.

## 4. Mechanical payload and battery swap interfaces (industry examples)

* **Freefly Smart Dovetail**: a payload quick release with mechanical connection plus electrical power/data; an open standard implementing the Pixhawk Payload Bus; not hot-swap [https://docs.freeflysystems.com/astro/other-user-manuals/ecosystem/development-tools/payload-mounting-interfaces, https://www.bhphotovideo.com/c/product/1746203-REG/freefly_910_00682_smart_dovetail_payload.html/overview]. Freefly "Toad in the Hole": attach-and-rotate clamp with a primary clamp and a secondary safety catch for heavy payloads, no fiddly alignment [https://www.bhphotovideo.com/c/product/1583041-REG/freefly_910_00626_toad_in_the_hole.html].
* **Bayonet quick release** on a ducted-fan UAV, replacing bolt/washer/locknut payload fixing that is hard to swap especially at night [https://patents.google.com/patent/US8162263B2/cg-RX-API-DMAC7.html].
* **Picatinny-style rail**: a 2026 modular platform says operators hot-swap modules without tools or screws and compares the interface to a Picatinny rail [https://www.unmannedsystemstechnology.com/2026/05/modular-drone-payload-platform-launches-for-uk-defence-public-safety/]; "hot swap" there is the vendor's claim.
* Cam-lock and quick-release plates: **no specific source found** [UNVERIFIED]; listed here as candidate mechanisms for engineers.
* A candidate list the app can model as geometry types (no endorsement): dovetail rail, round bayonet, cam-lock / quarter-turn, spring-loaded latch plate. Retention class and guide features are rule-file data; strength and fatigue are engineers' flags.

### 4.1 Blind-mate alignment versus print-then-mould tolerance (flag the dependence)

Blind-mate connectors (pogo blocks, floating board-to-board, guide posts) work only inside a stated misalignment budget (Samtec example: float 0.50 mm X / 0.20 mm Y, guide posts 0.89 mm initial misalignment; the figures are for those products only). The mate position error in the app's chain is a stack of: the part's own tolerance, the print tolerance of the prototype (rule value `PRC-PRINT-001.tolerance_mm`, a PLACEHOLDER), and later the EPP or injection tolerance, which is **different and not yet known**. Consequences to flag, not to calculate: (1) a connector that mates with a printed bay may not mate with an EPP bay if the EPP pocket tolerance is looser; (2) shrink, warp and print orientation change the position of the connector pocket, so the fit check must measure the **mated connector**, not just the envelope; (3) the connector's own float must exceed the stack of tolerances and no tolerance number is invented here.

## 5. Comparison tables by use case

(Based on the evidence above; ratings are not engineering data until verified.)

| Use case | Candidates | Why / why not |
|---|---|---|
| Battery hot swap (field), small end (5-10 kg class) | XT60 (if verified current allows), XT90-S | friction fit, hand mating, anti-spark in the -S |
| Battery hot swap, large end (above ~60-80 A cont.) | AS150, QS8-S, XT150; or a custom spring-loaded blind-mate block | only if the engineers verify the current rating (sources conflicted by 2.5x on AS150) |
| Payload power only | Molex Micro-Fit 3.0 / Mini-Fit Jr., Deutsch DT | 6-13 A class per circuit; DT is sealed and locking |
| Payload power + data | split: power (Mini-Fit Jr. or DT) + data (JST GH / CLIK-Mate / DTM); or a single multi-pin dock (JST-ZPD style as in Freefly) | separate housings avoid cross-keying; the Freefly example is a documented reference |
| High vibration | Deutsch DT/DTM/DTP, AMPSEAL 16, M8/M12 screw-lock, locking USB-C | positive lock; heavier and bigger |
| Blind mate | pogo / spring-loaded blocks with guide features; floating board-to-board with guide posts | needs a tolerance budget (section 4.1) |
| Ethernet payload | M12 X-coded (screw lock), or a rugged RJ45 | data only |

## 6. Data model proposal (`config/rules/connectors.yaml`, rule ids `CON-*`)

A connector is a **catalogue item** with fields the app can use for fit checks. Component files already planned (`connector: {id, family, mate_clearance_mm}`) reference `connectors.yaml` ids; payload interfaces (`PIF-*`) reference them too.

Fields per connector:

```
rule_id                 CON-<family>-NNN
id                      string, unique (e.g. xt90s)
family                  e.g. "XT", "Molex Mini-Fit Jr.", "Deutsch DT"
part_family_name        manufacturer family/series name
use                     battery_power | payload_power | payload_data | payload_power_data | ethernet
current_rating_a        continuous, as published by the cited source
peak_current_a          optional, momentary
voltage_rating_v
contact_resistance_mohm optional
contacts_count          number of power/signal positions
housing_mm              [length, width, height]  (mated and unmated both optional)
panel_cutout_mm         optional, footprint / cutout
mass_g                  mated pair or per half (state which in notes)
mating_cycles           optional
locking                 none | friction | latch | screw | bayonet | ratchet
blind_mate              bool
blind_mate_float_mm     optional [x, y]
anti_spark              bool
ip_rating               optional
source_url              the URL of the cited datasheet or listing
source_kind             mfr_datasheet | distributor | retail | measured | placeholder
verified                bool (false until an engineer checked the datasheet or a measured sample)
notes                   free text (caveats, conflicts)
```

Every number in this YAML sample is a PLACEHOLDER unless its `source_kind` is `mfr_datasheet` or `distributor`. In this session **no datasheet was opened**, so **no number is verified** (`verified: false` everywhere).

```yaml
# PLACEHOLDER EXAMPLE VALUES - NOT ENGINEERING DATA. Illustrative entries only.
meta: {status: PLACEHOLDER}
connectors:
  - rule_id: CON-XT-001
    id: xt60
    family: XT
    part_family_name: Amass XT60
    use: battery_power
    current_rating_a: 30            # from an Amass spec-sheet copy (secondary host); conflicts with retail 60 A
    peak_current_a: 60              # same source, momentary
    voltage_rating_v: 500
    contact_resistance_mohm: 0.55   # same source (XT60-M)
    housing_mm: [PLACEHOLDER, PLACEHOLDER, PLACEHOLDER]   # no drawing found; measure
    mass_g: 3.8                     # retail listing, male half
    mating_cycles: 1000             # distributor table, meaning inferred
    locking: friction
    blind_mate: false
    anti_spark: false
    source_url: https://mrsdprojects.ri.cmu.edu/2025teamb/wp-content/uploads/sites/84/2025/05/xt60.pdf
    source_kind: mfr_datasheet_copy
    verified: false
  - rule_id: CON-XT-002
    id: xt90s
    family: XT
    part_family_name: Amass XT90-S
    use: battery_power
    current_rating_a: 40            # TME listing; retail says 90 A+; unresolved
    voltage_rating_v: 500
    housing_mm: [PLACEHOLDER, PLACEHOLDER, PLACEHOLDER]
    mass_g: 8                       # retail, per half, XT90 nylon
    locking: friction
    blind_mate: false
    anti_spark: true
    source_url: https://www.tme.eu/lv/details/xt90s-f/savienojumi-dc/amass/
    source_kind: distributor
    verified: false
  - rule_id: CON-MOLEX-001
    id: molex_microfit_3
    family: Molex Micro-Fit 3.0
    part_family_name: Micro-Fit 3.0
    use: payload_power
    current_rating_a: 8.5           # Molex family maximum, 30 C rise, fully loaded; derating required
    voltage_rating_v: PLACEHOLDER
    housing_mm: [PLACEHOLDER, PLACEHOLDER, PLACEHOLDER]
    locking: latch
    blind_mate: false
    anti_spark: false
    source_url: https://www.digikey.at/htmldatasheets/production/1626160/0/0/1/0430300007.html
    source_kind: distributor
    verified: false
  - rule_id: CON-DT-001
    id: deutsch_dt
    family: Deutsch DT
    part_family_name: TE Deutsch DT
    use: payload_power_data
    current_rating_a: 13            # per contact size 16, 125 C, "all contacts"
    voltage_rating_v: PLACEHOLDER
    housing_mm: [PLACEHOLDER, PLACEHOLDER, PLACEHOLDER]
    locking: latch
    blind_mate: false
    anti_spark: false
    ip_rating: PLACEHOLDER          # IP67 to IP6K9K is quoted for DTM only
    source_url: https://www.digikey.at/de/htmldatasheets/production/1103152/0/0/1/dt-series.html
    source_kind: distributor
    verified: false
  - rule_id: CON-POGO-001
    id: pogo_block_generic
    family: spring-loaded
    part_family_name: PLACEHOLDER (custom block built from pogo pins)
    use: battery_power
    current_rating_a: PLACEHOLDER   # per-pin 2-13 A depending on pin; block rating = pins in parallel, engineers decide
    voltage_rating_v: PLACEHOLDER
    housing_mm: [PLACEHOLDER, PLACEHOLDER, PLACEHOLDER]
    locking: none
    blind_mate: true
    blind_mate_float_mm: [PLACEHOLDER, PLACEHOLDER]
    anti_spark: false
    source_url: https://mill-max.com/engineering-notebooks/spring-loaded-pogo-pins-connectors/faqs
    source_kind: placeholder
    verified: false
```

**Numbers that came from a cited manufacturer or distributor document (all via search summaries, not opened PDFs):** XT60 30 A / 60 A / 500 V / 0.55 mOhm (Amass spec-sheet copy); Anderson PP45 45 A / 600 V; Molex Micro-Fit 3.0 8.5 A; Molex Mini-Fit Jr. 9 A / 6 A / 13 A (HCS); Mini-Fit Sr. 50 A; JST GH 1.0 A / 50 V / 30 mOhm; Deutsch DT 13 A, DTM 7.5 A, DTP 25 A; AMPSEAL 16 up to 13 A (16/10/7 A by wire, 9/6/5 A all energised), 250 V DC; Mill-Max 9 A / 13 A pins and 100k-1M cycles; Samtec float 0.50 x 0.20 mm and 0.89 mm guide-post misalignment; M8 4 A/2 A per pin; Freefly Astro payload port 18-25.2 V, 4.5 A. **Everything else** (retail ratings, masses, QS8, AS150, XT150, EC5, Deans) is retail or conflicting and must be treated as PLACEHOLDER.

Cross-file checks proposed: every `connector.id` used in a component or `PIF-DEF-001` exists in `connectors.yaml`; `use` matches the role; an interface that lists a connector with `blind_mate: false` and `blind_mate_required: true` is a FAIL; `verified: false` is a WARN on any report that uses the connector (like the placeholder-rules release blocker).

## 7. Recommended default menus (a recommendation for the user's engineers to confirm, not a design rule)

* **Battery hot swap**: offer **XT90-S**, **XT60** (flagged "derating/verify" in the UI), **AS150** (anti-spark, flagged "rating conflict"), **QS8-S**, and **custom spring-loaded blind-mate block** (placeholder entry, engineer fills in). Reasoning: these are the families named by the user plus the common anti-spark large ones; the large UAV end (section 2.1) probably needs the larger two. EC5, Deans, bullets, XT150 and Powerpole stay in the catalogue but are off the default menu.
* **Payload power only**: **Molex Micro-Fit 3.0** and **Molex Mini-Fit Jr.** (the user already uses Molex), plus **Deutsch DT** for the sealed option.
* **Payload power + data**: **split**: power (Mini-Fit Jr. or DT) + data (**JST GH** for UART/CAN as used on FC-class boards, **verify**, or **CLIK-Mate**), Ethernet on **M12 X-coded**; or a **pogo-pin docking block** for a swappable hub.
* **High vibration**: **Deutsch DT/DTM**, **AMPSEAL 16**, M8/M12 screw-lock.
* **Blind mate**: pogo blocks with guide features; floating board-to-board with guide posts.
* Reasoning: these keep the menu to about 10 entries, each tied to a use case and to a user-named family; the conflict flags tell the engineers where the datasheet must be read.

## 8. What I could not verify

* All figures above need confirmation from the actual datasheet PDFs (not opened here). XT60 30 A vs 60 A; XT90/XT90-S 40 A vs 90 A; AS150 60 A vs 150 A; QS8 110-200 A and 450/600 V; EC5 50/60/120 A; Nano-Fit 3 A vs 8 A.
* **Dimensions / panel cutouts / mass** for XT, AS, QS, EC, Deans, Powerpole and every Molex/JST/Deutsch/AMPSEAL housing (no drawings read); no mating cycles for JST GH, Molex families, Deutsch, AMPSEAL.
* Molex Pico-Lock, Micro-Lock Plus ratings; JST SH; Mini-Fit Sr. pitch.
* Anti-spark mechanism details (resistor path) for XT90-S, AS150, QS8-S.
* Whether Pixhawk-class flight controllers use JST GH or SH on specific ports; the Freefly CAN pin assignments; the Pixhawk Payload Bus pin-level detail.
* Cam-lock and quick-release-plate examples and any bolt-pattern standard for payload plates; any drone-specific connector comparison.
* The current draws in section 2.1 are the author's assumptions.

## 9. Decisions to put to the user

1. Confirm the default menus (section 7) and which pack voltages (6S-14S) apply to which UAV class.
2. Provide or confirm datasheets and drawings for the connectors actually used (XT60, XT90, the pogo blocks, which Molex series) so `verified` can become true.
3. Do the large UAVs use anti-spark connectors, a separate pre-charge circuit, or both?
4. Is the payload hub powered-off-only (like Freefly) or hot-swap?
5. Split power and data (recommended) or a single multi-pin dock?
