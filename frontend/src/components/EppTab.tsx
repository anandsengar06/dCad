import type { Design } from "../api";
import { FAMILY_LABEL } from "../techniquesApi";

/** EPP moulded design summary: parting, spar channel, push-fit pockets, control surfaces, moulding checks per EPP part and the BOM by
 *  process family. Reads design.summary only (written by generate/epp_design.py). */
export default function EppTab({ d }: { d: Design }) {
  const s = d.summary as any;
  const parts = Object.fromEntries((d.parts ?? []).map((p) => [p.part_no, p]));
  return (
    <div style={{ display: "grid", gap: 14 }}>
      <div className="card">
        <h2>EPP moulded <span className="chip warn">rule checks only - not a mould design</span></h2>
        <ul style={{ lineHeight: 1.8, margin: 0 }}>
          <li>Parting: <b>{String(s.parting?.kind ?? "").replace("_", " ")}</b> ({s.parting?.rule_id}); shells {(s.shells ?? []).map((n: string) => parts[n]?.label ?? n).join(", ")}</li>
          {s.spar && <li>Spar: {s.spar.tube_diameter_mm} mm tube ({s.spar.tube_rule}) in a {s.spar.channel_diameter_mm} mm channel ({s.spar.radial_clearance_mm} mm radial clearance, {s.spar.rule_id});
            tube {s.spar.tube_length_mm} mm, channel closed at y = {s.spar.channel_end_y_mm} mm; retention: {s.spar.retention}</li>}
          {(s.components ?? []).map((c: any) => <li key={c.part_no}>Push-fit pocket: <b>{c.label}</b> ({c.component_id}), fit {c.fit_allowance_mm} mm per side, cover {c.cover} ({c.retention})</li>)}
          {(s.control_surfaces ?? []).map((c: any) => <li key={c.part_no}>Control surface <b>{c.name}</b>: {c.hinge_type} hinge, gap {c.gap_mm} mm</li>)}
          <li>Moulding checks at {Number(s.volume_per_month ?? 0).toLocaleString()} aircraft per month (see the Moulding tab for the full report).</li>
        </ul>
      </div>
      <div className="card" style={{ padding: 4 }}>
        <h2 style={{ padding: "12px 12px 0" }}>Moulding checks per EPP part</h2>
        <table><thead><tr><th>Part</th><th>Pull</th><th className="num">Min draft</th><th className="num">Below rule draft</th><th className="num">Undercut</th><th className="num">Fill guns</th><th>Pass / review / fail</th></tr></thead>
          <tbody>{Object.entries(s.moulding ?? {}).map(([no, m]: [string, any]) => (
            <tr key={no}><td><b>{parts[no]?.label ?? no}</b><div className="muted">{no}</div></td><td>{m.pull}</td><td className="num">{m.min_draft_deg} deg</td>
              <td className="num">{m.deficient_area_mm2} mm2</td><td className="num">{m.undercut_area_mm2} mm2</td><td className="num">{m.fill_guns}</td>
              <td>{m.findings.PASS} / {m.findings.WARN} / {m.findings.FAIL}{m.draft_correction && <div className="muted">draft correction: {m.draft_correction.status ?? "derived"} (recorded only)</div>}</td></tr>))}
          </tbody></table>
      </div>
      <div className="card" style={{ padding: 4 }}>
        <h2 style={{ padding: "12px 12px 0" }}>Bill of materials by process family</h2>
        <table><thead><tr><th>Part</th><th>Make / buy</th><th>Process family</th><th>DFM process</th><th className="num">Mass</th></tr></thead>
          <tbody>{(s.bom ?? []).map((b: any) => (
            <tr key={b.part_no}><td><b>{parts[b.part_no]?.label ?? b.part_no}</b><div className="muted">{b.part_no}</div></td><td>{b.make_buy}</td>
              <td>{FAMILY_LABEL[b.process_family] ?? b.process_family}</td><td>{b.dfm_process ?? "-"}</td><td className="num">{parts[b.part_no]?.mass_g?.toFixed(1)} g</td></tr>))}
          </tbody></table>
      </div>
    </div>
  );
}
