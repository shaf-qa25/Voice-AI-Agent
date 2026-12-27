import { useEffect, useState } from "react";
import { AlertTriangle, BookOpen, Calendar, PhoneCall, ShieldCheck } from "lucide-react";
import { api } from "./api";
import { CallSimulator } from "./components/CallSimulator";
import { HumanReviewView } from "./components/HumanReviewView";
import { RagView } from "./components/RagView";
import { ScheduleView } from "./components/ScheduleView";
import type { ApiHealth } from "./types";

type Tab = "simulator" | "schedule" | "rag" | "review";

export default function App() {
  const [tab, setTab] = useState<Tab>("simulator");
  const [health, setHealth] = useState<ApiHealth | null>(null);
  const [reviewCount, setReviewCount] = useState(0);

  const refreshMeta = () => {
    api.health().then(setHealth).catch(() => setHealth(null));
    api.humanReviewList().then((r) => setReviewCount(r.length)).catch(() => {});
  };

  useEffect(() => {
    refreshMeta();
  }, []);

  const tabs: { id: Tab; label: string; icon: typeof PhoneCall; badge?: number }[] = [
    { id: "simulator", label: "Call Simulator", icon: PhoneCall },
    { id: "schedule", label: "Schedule & Techs", icon: Calendar },
    { id: "rag", label: "RAG Assistant", icon: BookOpen },
    { id: "review", label: "Human Review", icon: AlertTriangle, badge: reviewCount },
  ];

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="sticky top-0 z-10 border-b border-slate-800 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-5 py-3">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-500/20 text-emerald-300">
              <PhoneCall className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-sm font-bold tracking-tight text-white">
                Shramii Voice AI Agent
              </h1>
              <p className="text-[11px] text-slate-400">
                LangGraph · Gemini · Neon pgvector · MongoDB Atlas · LangSmith
              </p>
            </div>
          </div>

          <nav className="flex flex-wrap gap-1.5">
            {tabs.map((t) => {
              const Icon = t.icon;
              return (
                <button
                  key={t.id}
                  onClick={() => setTab(t.id)}
                  className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    tab === t.id
                      ? "bg-emerald-600 text-white"
                      : "text-slate-300 hover:bg-slate-800"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {t.label}
                  {typeof t.badge === "number" && t.badge > 0 && (
                    <span className="rounded-full bg-amber-500 px-1.5 text-[10px] font-bold text-slate-950">
                      {t.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          <div className="flex items-center gap-2 text-[11px]">
            <ShieldCheck
              className={`h-4 w-4 ${
                health?.status === "healthy" ? "text-emerald-400" : "text-amber-400"
              }`}
            />
            <span className="text-slate-400">
              {health?.status === "healthy" ? "All Services Live" : "Connecting..."}
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-5 py-6">
        {tab === "simulator" && <CallSimulator onDataChanged={refreshMeta} />}
        {tab === "schedule" && <ScheduleView />}
        {tab === "rag" && <RagView />}
        {tab === "review" && <HumanReviewView onDataChanged={refreshMeta} />}
      </main>
    </div>
  );
}
