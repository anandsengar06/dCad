import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import CncTab from "../components/CncTab";

/** CNC machining of a confirmed upload (assembly): machined parts, setups, stock, cycle time and cost, nesting, machine hours. */
export default function UploadCnc() {
  const uid = Number(useParams().uid);
  const { data: up } = useQuery({ queryKey: ["upload", uid], queryFn: () => api.getUpload(uid) });
  return (
    <>
      <p>{up && <Link to={`/projects/${up.project_id}`}>&larr; Project</Link>}</p>
      <div className="pagehead"><div><div className="eyebrow">CNC machining</div><h1>{up?.filename ?? `Upload ${uid}`}</h1>
        <p>Ribs and plates (router), fittings and joint blocks (3-axis mill), pins and bushings (lathe): machinability, setups, stock, cycle time, cost and nesting. Rule checks and estimates only - CAM is done in your CAM system.</p></div>
        <div className="row"><Link className="btn" to={`/uploads/${uid}/production`}>Production plan</Link><Link className="btn" to={`/uploads/${uid}/assembly`}>Assembly bodies</Link></div></div>
      <CncTab t="upload" id={uid} />
    </>
  );
}
