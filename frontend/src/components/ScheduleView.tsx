import { useEffect, useState } from "react";
import { Calendar, RefreshCw, Users, Wrench } from "lucide-react";
import { api } from "../api";
import type { ScheduleItem, TechnicianAvailability, WaitingListItem } from "../types";

export function ScheduleView() {
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
  const [date, setDate] = useState(tomorrow);
  const [schedule, setSchedule] = useState<ScheduleItem[]>([]);
  const [techAvail, setTechAvail] = useState<TechnicianAvailability[]>([]);
  const [waiting, setWaiting] = useState<WaitingListItem[]>([]);
  const [buildMsg, setBuildMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const loadAll = async (targetDate = date) => {
    setLoading(true);
    try {
      const [sched, techs, wl] = await Promise.all([
        api.schedule(targetDate),
        api.technicians(),
        api.waitingList(),
      ]);
      setSchedule(sched);
      setWaiting(wl);
      const avails = await Promise.all(
        techs.map((t) => api.technicianAvailability(t.id, targetDate))
      );
      setTechAvail(avails);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll(date);
  }, [date]);

  const handleBuild = async () => {
    setLoading(true);
    setBuildMsg(null);
    try {
      const res = await api.buildSchedule(date);
      setBuildMsg(
        `Evaluated ${res.total_visits_evaluated} visits · Assigned: ${res.assigned_count} · Waiting-list filled: ${res.waiting_list_filled_count} · Escalated: ${res.escalated_count}`
      );
      await loadAll(date);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex items-center gap-3">
          <Calendar className="h-5 w-5 text-emerald-400" />
          <input
            type="date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => loadAll(date)}
            disabled={loading}
            className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
          <button
            onClick={handleBuild}
            disabled={loading}
            className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            Build Schedule (Agent 3)
          </button>
        </div>
      </div>

      {buildMsg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-200">
          {buildMsg}
        </div>
      )}

      {/* Technician Availability Grid */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {techAvail.map((t) => (
          <div key={t.technician_id} className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <div className="flex items-center gap-2">
              <Wrench className="h-4 w-4 text-sky-400" />
              <h3 className="font-semibold text-slate-100">{t.technician_name}</h3>
            </div>
            <p className="mt-1 text-xs text-slate-400">{t.skills.join(" · ")}</p>
            <div className="mt-3 grid grid-cols-2 gap-2">
              {t.slots.map((s) => (
                <div
                  key={s.time_slot}
                  className={`rounded-lg border px-2.5 py-1.5 text-xs ${
                    s.available
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                      : "border-rose-500/30 bg-rose-500/10 text-rose-300"
                  }`}
                >
                  <div className="font-medium">{s.time_slot}</div>
                  <div className="text-[11px] opacity-80">
                    {s.available ? "Free" : `Booked (#${s.visit_id})`}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>

      {/* Assigned Schedule Table */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <h3 className="mb-3 text-sm font-semibold text-slate-200">
          Final Schedule ({schedule.length})
        </h3>
        {schedule.length === 0 ? (
          <p className="text-sm text-slate-500">
            No assigned visits for {date} yet. Confirm visits in Call Simulator and click{" "}
            <strong>Build Schedule</strong>.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="py-2 pr-3">Slot</th>
                  <th className="py-2 pr-3">Technician</th>
                  <th className="py-2 pr-3">Customer</th>
                  <th className="py-2 pr-3">Appliance</th>
                  <th className="py-2 pr-3">Source</th>
                  <th className="py-2">Decision Reason</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 text-slate-200">
                {schedule.map((row) => (
                  <tr key={row.id}>
                    <td className="py-2.5 pr-3 font-mono">{row.time_slot}</td>
                    <td className="py-2.5 pr-3 font-medium">{row.technician_name}</td>
                    <td className="py-2.5 pr-3">{row.customer_name}</td>
                    <td className="py-2.5 pr-3">{row.appliance_type}</td>
                    <td className="py-2.5 pr-3">
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-[11px]">
                        {row.assignment_source}
                      </span>
                    </td>
                    <td className="py-2.5 text-slate-400">{row.decision_reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Waiting List */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-3 flex items-center gap-2">
          <Users className="h-4 w-4 text-amber-400" />
          <h3 className="text-sm font-semibold text-slate-200">
            Waiting List ({waiting.length})
          </h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 text-slate-400">
              <tr>
                <th className="py-2 pr-3">Customer</th>
                <th className="py-2 pr-3">Appliance</th>
                <th className="py-2 pr-3">Preferred Slot</th>
                <th className="py-2 pr-3">Priority</th>
                <th className="py-2">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 text-slate-200">
              {waiting.map((w) => (
                <tr key={w.id}>
                  <td className="py-2 pr-3 font-medium">{w.customer_name}</td>
                  <td className="py-2 pr-3">{w.appliance_type}</td>
                  <td className="py-2 pr-3 font-mono">{w.preferred_slot}</td>
                  <td className="py-2 pr-3">{w.priority}</td>
                  <td className="py-2">{w.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
