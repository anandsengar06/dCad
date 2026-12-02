import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import AssemblyTab from "../components/AssemblyTab";

/** Assembly work instructions, line balance and fixtures for a confirmed upload (e.g. a multi-body assembly). */
export default function UploadWorkInstructions() {
  const uid = Number(useParams().uid);
  const { data: up } = useQuery({ queryKey: ["upload", uid], queryFn: () => api.getUpload(uid) });
  return (
    <>
      <p>{up && <Link to={`/projects/${up.project_id}`}>&larr; Project</Link>}</p>
      <div className="pagehead"><div><div className="eyebrow">Work instructions</div><h1>{up?.filename ?? `Upload ${uid}`}</h1>
        <p>Joint graph, station-based assembly sequence, step-by-step work instructions with torque and cure steps, line balance, jigs and fixtures.
          Rule-checked instructions only; placeholder rule values.</p></div>
        <div className="row"><Link className="btn" to={`/uploads/${uid}/production`}>Production plan</Link><Link className="btn" to={`/uploads/${uid}/view`}>Open viewer</Link></div></div>
      <AssemblyTab t="upload" id={uid} />
    </>
  );
}
