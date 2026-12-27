import { useState } from "react";
import { AlertTriangle, BookOpen, CheckCircle2, Search } from "lucide-react";
import { api } from "../api";
import type { RagResponse } from "../types";

const SAMPLE_QUESTIONS = [
  "How much does AC gas refill cost?",
  "What is your warranty policy?",
  "What is the inspection visiting charge?",
  "How much does commercial wine cooler compressor replacement cost?",
];

export function RagView() {
  const [question, setQuestion] = useState("");
  const [language, setLanguage] = useState<"english" | "hindi" | "hinglish">("english");
  const [result, setResult] = useState<RagResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ask = async (q = question) => {
    if (!q.trim()) return;
    setLoading(true);
    setError(null);
    setQuestion(q);
    try {
      setResult(await api.queryRag(q.trim(), language));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
        <div className="flex items-center gap-2 text-slate-200">
          <BookOpen className="h-5 w-5 text-emerald-400" />
          <h2 className="font-semibold">Grounded FAQ & Repair Price Assistant (Neon pgvector)</h2>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && ask()}
            placeholder="Ask about repair prices, warranty, cancellation policy..."
            className="min-w-[260px] flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
          />
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value as "english" | "hindi" | "hinglish")}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          >
            <option value="english">English</option>
            <option value="hinglish">Hinglish</option>
            <option value="hindi">Hindi</option>
          </select>
          <button
            onClick={() => ask()}
            disabled={loading || !question.trim()}
            className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            <Search className="h-4 w-4" /> {loading ? "Searching..." : "Ask RAG"}
          </button>
        </div>
        <div className="mt-3 flex flex-wrap gap-1.5">
          {SAMPLE_QUESTIONS.map((q) => (
            <button
              key={q}
              onClick={() => ask(q)}
              className="rounded-full border border-slate-700 bg-slate-950 px-3 py-1 text-xs text-slate-300 hover:border-emerald-500/50 hover:text-emerald-300"
            >
              {q}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {result && (
        <div className="space-y-4">
          <div
            className={`rounded-xl border p-5 ${
              result.escalation_required
                ? "border-amber-500/40 bg-amber-500/10"
                : "border-emerald-500/40 bg-emerald-500/10"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold">
                {result.escalation_required ? (
                  <>
                    <AlertTriangle className="h-4 w-4 text-amber-300" />
                    <span className="text-amber-200">Escalated to Human (Not in Knowledge Base)</span>
                  </>
                ) : (
                  <>
                    <CheckCircle2 className="h-4 w-4 text-emerald-300" />
                    <span className="text-emerald-200">Grounded Answer</span>
                  </>
                )}
              </div>
              <span className="font-mono text-xs text-slate-300">
                top similarity: {result.top_similarity.toFixed(3)}
              </span>
            </div>
            <p className="mt-3 text-sm text-slate-100">{result.answer}</p>
            {result.escalation_reason && (
              <p className="mt-2 text-xs text-amber-200/80">Reason: {result.escalation_reason}</p>
            )}
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <h3 className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-400">
              Retrieved Source Chunks ({result.sources.length})
            </h3>
            <div className="space-y-2.5">
              {result.sources.map((src) => (
                <div key={src.chunk_id} className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs">
                  <div className="flex items-center justify-between text-slate-400">
                    <span className="font-medium text-sky-300">
                      {src.source_doc} · {src.section_title}
                    </span>
                    <span className="font-mono">sim: {src.similarity.toFixed(3)}</span>
                  </div>
                  <p className="mt-1.5 whitespace-pre-line text-slate-300">{src.content}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
