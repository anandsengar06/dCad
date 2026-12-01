import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import MouldingTab from "../components/MouldingTab";

/** Mould-ready geometry checks (parting line, draft, gates, ejection, shrink) and the tooling list for a confirmed upload. */
export default function UploadMoulding() {
  const uid = Number(useParams().uid);
  const { data: up } = useQuery({ queryKey: ["upload", uid], queryFn: () => api.getUpload(uid) });
  return (
    <>
      <p>{up && <Link to={`/projects/${up.project_id}`}>&larr; Project</Link>}</p>
      <div className="pagehead"><div><div className="eyebrow">Moulding</div><h1>{up?.filename ?? `Upload ${uid}`}</h1>
        <p>Parting line, draft, gates and flow, clamp force, shrink, ejection and the tooling list per moulded part. Rule checks and estimates only.</p></div>
        <div className="row"><Link className="btn" to={`/uploads/${uid}/production`}>Production plan</Link><Link className="btn" to={`/uploads/${uid}/view`}>Open viewer</Link></div></div>
      <MouldingTab t="upload" id={uid} />
    </>
  );
}
