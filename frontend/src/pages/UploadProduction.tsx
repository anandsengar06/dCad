import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import ProductionTab from "../components/ProductionTab";

/** Production plan (DFM, process comparison, cost and capacity estimates) for a confirmed upload, e.g. a multi-body assembly. */
export default function UploadProduction() {
  const uid = Number(useParams().uid);
  const { data: up } = useQuery({ queryKey: ["upload", uid], queryFn: () => api.getUpload(uid) });
  return (
    <>
      <p>{up && <Link to={`/projects/${up.project_id}`}>&larr; Project</Link>}</p>
      <div className="pagehead"><div><div className="eyebrow">Production plan</div><h1>{up?.filename ?? `Upload ${uid}`}</h1>
        <p>DFM checks per part, process comparison and cost / capacity estimates. Rule checks and estimates only.</p></div>
        <Link className="btn" to={`/uploads/${uid}/view`}>Open viewer</Link></div>
      <ProductionTab t="upload" id={uid} />
    </>
  );
}
