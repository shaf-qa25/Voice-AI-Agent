import React from "react";
import { HOW_IT_WORKS_STEPS } from "../../data/landingContent";
import { SmallApplianceIcon } from "./Illustrations";

const STEP_ICONS: Array<"ac" | "washer" | "fridge" | "shield"> = [
  "ac",
  "washer",
  "fridge",
  "shield",
];

export function HowItWorksSection() {
  return (
    <section id="how-it-works" className="py-16 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="max-w-2xl">
          <p className="mb-3 inline-flex rounded-full bg-[#C8FF18] px-3 py-1 text-xs font-extrabold uppercase tracking-wider text-[#111111]">
            How It Works
          </p>
          <h2 className="text-3xl font-extrabold tracking-[-0.03em] text-[#111111] sm:text-5xl">
            Three focused agents,{" "}
            <span className="font-serif-italic font-normal text-[#3158F5]">
              one stateful graph.
            </span>
          </h2>
          <p className="mt-4 text-base leading-relaxed text-[#57534E] sm:text-lg">
            Powered by the real LangGraph v2 pipeline (B1 → B2 → B3) with PostgreSQL checkpointing
            and strict human safety overrides.
          </p>
        </div>

        <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {HOW_IT_WORKS_STEPS.map((item, idx) => (
            <div
              key={item.step}
              className={`flex flex-col justify-between rounded-[28px] p-6 transition hover:-translate-y-1 ${item.color} shadow-[0_18px_40px_-20px_rgba(17,17,17,0.28)]`}
            >
              <div>
                <div className="flex items-center justify-between">
                  <span className="text-sm font-black tracking-widest opacity-80">
                    {item.step}
                  </span>
                  <SmallApplianceIcon kind={STEP_ICONS[idx]} className="h-10 w-10" />
                </div>
                <h3 className="mt-6 text-2xl font-extrabold tracking-tight">
                  {item.title}
                </h3>
                <p className="mt-1 text-xs font-bold uppercase tracking-wider opacity-75">
                  {item.subtitle}
                </p>
                <p className="mt-3 text-sm leading-relaxed opacity-90">
                  {item.description}
                </p>
              </div>
              <div className="mt-6">
                <span className="inline-flex rounded-full bg-black/15 px-3 py-1 text-xs font-bold">
                  {item.pill}
                </span>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
