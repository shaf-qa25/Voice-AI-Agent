import React, { useState } from "react";
import { Bot, User, Sparkles } from "lucide-react";
import { DEMO_SCENARIOS } from "../../data/landingContent";

export function ProductDemoSection({
  onNavigate,
}: {
  onNavigate: (path: string) => void;
}) {
  const [activeId, setActiveId] = useState(DEMO_SCENARIOS[0].id);
  const active = DEMO_SCENARIOS.find((s) => s.id === activeId) ?? DEMO_SCENARIOS[0];

  return (
    <section id="demo" className="py-16 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
          <div className="max-w-2xl">
            <p className="mb-3 inline-flex items-center gap-1.5 rounded-full bg-[#3158F5]/10 px-3 py-1 text-xs font-bold uppercase tracking-wider text-[#3158F5]">
              <Sparkles className="h-3.5 w-3.5" />
              Example Bilingual Flow
            </p>
            <h2 className="text-3xl font-extrabold tracking-[-0.03em] text-[#111111] sm:text-5xl">
              Sounds natural to{" "}
              <span className="font-serif-italic font-normal text-[#8337ED]">
                every Indian household.
              </span>
            </h2>
          </div>

          <div className="flex flex-wrap gap-2">
            {DEMO_SCENARIOS.map((scenario) => {
              const selected = scenario.id === active.id;
              return (
                <button
                  key={scenario.id}
                  type="button"
                  onClick={() => setActiveId(scenario.id)}
                  className={`rounded-full px-4 py-2 text-sm font-bold transition ${
                    selected
                      ? `${scenario.accent} ${scenario.accentText} shadow-md`
                      : "border border-[#111111]/12 bg-white text-[#111111]/75 hover:border-[#111111]/30 hover:text-[#111111]"
                  }`}
                >
                  {scenario.label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="shramii-card mt-8 overflow-hidden rounded-[32px]">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#111111]/8 bg-[#111111] px-6 py-4 text-white">
            <div className="flex items-center gap-3">
              <div className="flex gap-1.5">
                <span className="h-3 w-3 rounded-full bg-[#FF6B2C]" />
                <span className="h-3 w-3 rounded-full bg-[#C8FF18]" />
                <span className="h-3 w-3 rounded-full bg-[#06B6D4]" />
              </div>
              <span className="text-sm font-semibold">{active.appliance}</span>
              <span className="rounded-full bg-white/15 px-2.5 py-0.5 text-xs font-medium text-white/85">
                {active.language}
              </span>
            </div>
            <span className="rounded-full bg-[#C8FF18] px-3 py-1 text-xs font-extrabold tracking-wide text-[#111111]">
              {active.outcomeBadge}
            </span>
          </div>

          <div className="space-y-4 bg-white p-6 sm:p-8">
            <p className="text-xs font-medium text-[#57534E]">
              Illustrative conversation preview — test live backend responses in the{" "}
              <a
                href="/demo"
                onClick={(e) => {
                  e.preventDefault();
                  onNavigate("/demo");
                }}
                className="font-bold text-[#3158F5] underline underline-offset-2"
              >
                Try Live Demo page
              </a>{" "}
              below.
            </p>
            {active.messages.map((msg, idx) => {
              const isAgent = msg.role === "agent";
              return (
                <div
                  key={`${active.id}-${idx}`}
                  className={`flex gap-3 ${isAgent ? "justify-start" : "justify-end"}`}
                >
                  {isAgent && (
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl bg-[#111111] text-[#C8FF18]">
                      <Bot className="h-4 w-4" />
                    </div>
                  )}
                  <div
                    className={`max-w-xl rounded-[24px] px-5 py-3.5 ${
                      isAgent
                        ? "rounded-tl-md bg-[#F7F6F3] text-[#111111] ring-1 ring-[#111111]/8"
                        : `${active.accent} ${active.accentText} rounded-tr-md`
                    }`}
                  >
                    <p className="text-[15px] font-medium leading-relaxed">{msg.text}</p>
                    <p
                      className={`mt-1.5 text-[11px] font-semibold ${
                        isAgent ? "text-[#57534E]" : "opacity-80"
                      }`}
                    >
                      {msg.meta}
                    </p>
                  </div>
                  {!isAgent && (
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl bg-[#C8FF18] text-[#111111]">
                      <User className="h-4 w-4" />
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
}
