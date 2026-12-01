import { Link } from "react-router-dom";
import "../guide/guide.css";

/** Small "?" link to the matching user-guide section (frontend/src/guide). */
export default function HelpLink({ to, label }: { to: string; label: string }) {
  return (
    <div className="helprow">
      <Link className="helplink" to={`/guide/${to}`} title={`How to use ${label} (user guide)`} aria-label={`Guide: ${label}`}><span className="q">?</span>Guide: {label}</Link>
    </div>
  );
}
