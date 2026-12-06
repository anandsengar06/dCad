import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { isUsable } from "../components/TechniquePicker";
import { techApi } from "../techniquesApi";

/** The person's last technique and volume on this computer. Same storage key as the full design page, so both agree. */
const LAST_KEY = "dronecad.newDesign.last";
export const readLast = (): { technique_id?: string; volume?: string } => { try { return JSON.parse(localStorage.getItem(LAST_KEY) ?? "{}") ?? {}; } catch { return {}; } };
export const writeLast = (v: { technique_id?: string; volume?: string }) => { try { localStorage.setItem(LAST_KEY, JSON.stringify({ ...readLast(), ...v })); } catch { /* storage blocked */ } };

/** The recommended way to make the part: the same selection rule the full page uses (your last choice if it can be generated, else the best
 *  suitable technique that can be generated at this volume). Works before the part is confirmed (by the part type the person is about to
 *  confirm) and after (by the stored upload), so the one-line 'EPP moulded for 1,000/month' is there before the button is pressed. */
export function useRecommend(uid: number | null, uploadReady: boolean, partClass: string | null) {
  const [last] = useState(readLast);
  const [vol, setVol] = useState(last.volume && Number(last.volume) > 0 ? last.volume : "1000");
  const vpm = Number(vol) > 0 ? Number(vol) : null;
  const [technique, setTechnique] = useState(""); const [method, setMethod] = useState("print"); const [picked, setPicked] = useState(false);
  const [why, setWhy] = useState<"last" | "best" | "only" | "">("");
  const { data: rules } = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  const q = useQuery({ queryKey: ["techniques", "ws", uid, uploadReady, partClass, vpm], enabled: uid !== null && (uploadReady || !!partClass),
    queryFn: () => techApi.catalogue({ volume_per_month: vpm, upload_id: uploadReady ? uid : null, part_class: uploadReady ? null : partClass }), placeholderData: (p) => p });
  const { data: cat, error: catError, refetch } = q;
  useEffect(() => {
    if (!cat || picked) return;
    const usable = cat.techniques.filter(isUsable);
    const prev = last.technique_id ? usable.find((t) => t.id === last.technique_id) : undefined;
    const suitable = usable.find((t) => t.verdict !== "not_suitable");
    const t = prev ?? suitable ?? usable[0];
    if (t) { setTechnique(t.id); setMethod(t.generator_method); setWhy(prev ? "last" : suitable ? "best" : "only"); }
  }, [cat, picked, last.technique_id]);
  const sel = cat?.techniques.find((t) => t.id === technique);
  const printer = rules?.printers.find((p) => p.default) ?? rules?.printers[0];
  const material = printer?.supported_materials[0] ?? "";
  const noGenerator = !!cat && cat.techniques.filter(isUsable).length === 0;
  const body = (who: string) => ({ method, technique_id: technique || null, printer_id: method === "print" ? printer?.id : null, material_id: method === "print" ? material : null,
    segments: null, infill_pct: null, quick_release: method === "print", created_by: who, fuselage_upload_id: null, wing_x_mm: null,
    ...(method === "epp_moulded" ? { volume_per_month: vpm, draft_fix: false } : {}) });
  return { cat, catError, refetch, fresh: !q.isPlaceholderData, sel, method, technique, why, picked, vol, vpm, printer, material, noGenerator, last, body,
    setVol: (v: string) => { setVol(v); writeLast({ volume: v }); setPicked(false); },
    pick: (id: string, m: string) => { setPicked(true); setTechnique(id); setMethod(m); writeLast({ technique_id: id }); },
    ok: !!sel && (method !== "print" || (!!printer && !!material)) };
}
