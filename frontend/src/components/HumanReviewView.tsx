import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, RefreshCw } from "lucide-react";
import { api } from "../api";
import type { HumanReviewDetail, HumanReviewSummary, Technician } from "../types";

export function HumanReviewView({ onDataChanged }: { onDataChanged: () => void }) {
  const [cases, setCases] = useState<HumanReviewSummary[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<HumanReviewDetail | null>(null);
  const [techs, setTechs] = useState<Technician[]>([]);
  const [action, setAction] = useState<
    "assign_slot" | "cancel_visit" | "mark_dnc" | "close_resolved" | "keep_escalated"
  >("close_resolved");
  const [techId, setTechId] = useState<number>(1);
  const [slot, setSlot] = useState("14:00-16:00");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const loadList = async () => {
    setLoading(true);
    try {
      const [list, techList] = await Promise.all([api.humanReviewList(), api.technicians()]);
      setCases(list);
      setTechs(techList);
      if (techList.length > 0) setTechId(techList[0].id);
      if (list.length > 0 && !selectedId) {
        setSelectedId(list[0].visit_id);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadList();
  }, []);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    api.humanReviewDetail(selectedId).then(setDetail).catch(() => setDetail(null));
  }, [selectedId]);

  const handleResolve = async () => {
    if (!selectedId || !note.trim()) return;
    setLoading(true);
    setMsg(null);
    try {
      const res = await api.resolveHumanReview(selectedId, {
        action,
        note: note.trim(),
        ...(action === "assign_slot" ? { technician_id: techId, time_slot: slot } : {}),
      });
      setMsg(res.message);
      setNote("");
      await loadList();
      const updated = await api.humanReviewDetail(selectedId);
      setDetail(updated);
      onDataChanged();
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      <div className="space-y-3 lg:col-span-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-200">
            Escalated Cases ({cases.length})
          </h3>
          <button
            onClick={loadList}
            className="rounded-lg border border-slate-700 bg-slate-900 p-1.5 text-slate-300 hover:bg-slate-800"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>
        </div>
        {cases.length === 0 ? (
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6 text-center text-sm text-slate-500">
            <CheckCircle2 className="mx-auto mb-2 h-6 w-6 text-emerald-500" />
            No escalated cases right now.
          </div>
        ) : (
          cases.map((c) => (
            <button
              key={c.visit_id}
              onClick={() => setSelectedId(c.visit_id)}
              className={`w-full rounded-xl border p-3.5 text-left transition ${
                selectedId === c.visit_id
                  ? "border-amber-500/60 bg-amber-500/10"
                  : "border-slate-800 bg-slate-900/70 hover:border-slate-700"
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold text-slate-100">{c.customer_name}</span>
                <span className="rounded bg-amber-500/20 px-2 py-0.5 text-[10px] font-medium uppercase text-amber-300">
                  {c.priority}
                </span>
              </div>
              <p className="mt-1 text-xs text-slate-400">
                #{c.visit_id} · {c.appliance_type} · {c.time_slot}
              </p>
              {c.escalation_reason && (
                <p className="mt-1.5 line-clamp-2 text-xs text-amber-200/80">
                  {c.escalation_reason}
                </p>
              )}
            </button>
          ))
        )}
      </div>

      <div className="space-y-4 lg:col-span-8">
        {!detail ? (
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-500">
            Select an escalated case to inspect MongoDB transcripts, extracted JSON, and decision logs.
          </div>
        ) : (
          <>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="flex items-center gap-2 text-base font-semibold text-slate-100">
                    <AlertTriangle className="h-4 w-4 text-amber-400" />
                    Visit #{detail.visit.id} — {detail.visit.customer?.name}
                  </h3>
                  <p className="mt-1 text-xs text-slate-400">
                    {detail.visit.appliance_type} · {detail.visit.scheduled_date} ({detail.visit.time_slot}) ·
                    Status: <span className="text-slate-200">{detail.visit.status}</span>
                  </p>
                </div>
              </div>

              <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
                <select
                  value={action}
                  onChange={(e) => setAction(e.target.value as typeof action)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                >
                  <option value="close_resolved">Close & Confirm</option>
                  <option value="assign_slot">Assign Technician Slot</option>
                  <option value="cancel_visit">Cancel & Backfill</option>
                  <option value="mark_dnc">Mark Do-Not-Call</option>
                  <option value="keep_escalated">Keep Escalated</option>
                </select>
                {action === "assign_slot" && (
                  <>
                    <select
                      value={techId}
                      onChange={(e) => setTechId(Number(e.target.value))}
                      className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                    >
                      {techs.map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.name} ({t.skills.join(", ")})
                        </option>
                      ))}
                    </select>
                    <select
                      value={slot}
                      onChange={(e) => setSlot(e.target.value)}
                      className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                    >
                      <option value="09:00-11:00">09:00-11:00</option>
                      <option value="11:00-13:00">11:00-13:00</option>
                      <option value="14:00-16:00">14:00-16:00</option>
                      <option value="16:00-18:00">16:00-18:00</option>
                    </select>
                  </>
                )}
              </div>
              <div className="mt-3 flex gap-2">
                <input
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="Enter resolution note..."
                  className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                />
                <button
                  onClick={handleResolve}
                  disabled={loading || !note.trim()}
                  className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                >
                  Resolve
                </button>
              </div>
              {msg && <p className="mt-2 text-xs text-emerald-300">{msg}</p>}
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <h4 className="mb-2 text-xs font-semibold text-slate-300">
                  Call Transcripts ({detail.call_transcripts.length})
                </h4>
                <pre className="max-h-56 overflow-auto rounded-lg bg-slate-950 p-3 text-[11px] text-slate-300">
                  {JSON.stringify(detail.call_transcripts, null, 2)}
                </pre>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <h4 className="mb-2 text-xs font-semibold text-slate-300">
                  Decision Logs ({detail.decision_logs.length})
                </h4>
                <pre className="max-h-56 overflow-auto rounded-lg bg-slate-950 p-3 text-[11px] text-sky-300">
                  {JSON.stringify(detail.decision_logs, null, 2)}
                </pre>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
