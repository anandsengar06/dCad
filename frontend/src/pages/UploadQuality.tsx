import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import QualityTab from "../components/QualityTab";

/** Inspection and quality plan for a confirmed upload, e.g. a multi-body assembly. */
export default function UploadQuality() {
  const uid = Number(useParams().uid);
  const { data: up } = useQuery({ queryKey: ["upload", uid], queryFn: () => api.getUpload(uid) });
  return (
    <>
      <p>{up && <Link to={`/projects/${up.project_id}`}>&larr; Project</Link>}</p>
      <div className="pagehead"><div><div className="eyebrow">Quality plan</div><h1>{up?.filename ?? `Upload ${uid}`}</h1>
        <p>Key characteristics, tolerance stacks, sampling, control plan and FAI form. Rule-checked planning only.</p></div>
        <Link className="btn" to={`/uploads/${uid}/production`}>Production plan</Link></div>
      <QualityTab t="upload" id={uid} />
    </>
  );
}
