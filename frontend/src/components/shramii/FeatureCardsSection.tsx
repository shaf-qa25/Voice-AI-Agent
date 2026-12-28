import React from "react";
import { FEATURE_CARDS } from "../../data/landingContent";

export function FeatureCardsSection() {
  return (
    <section id="features" className="py-16 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
          <div className="max-w-2xl">
            <p className="mb-3 inline-flex rounded-full bg-[#8337ED]/12 px-3 py-1 text-xs font-extrabold uppercase tracking-wider text-[#8337ED]">
              Built for Real Ops
            </p>
            <h2 className="text-3xl font-extrabold tracking-[-0.03em] text-[#111111] sm:text-5xl">
              Playful on the surface,{" "}
              <span className="font-serif-italic font-normal text-[#FF6B2C]">
                bulletproof underneath.
              </span>
            </h2>
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-[#57534E]">
            Every call decision, slot assignment, and safety escalation stays verifiable,
            auditable, and deterministic.
          </p>
        </div>

        <div className="mt-10 grid gap-5 md:grid-cols-3">
          {FEATURE_CARDS.map((card) => (
            <article
              key={card.title}
              className={`${card.span} ${card.bg} ${card.text} flex min-h-[210px] flex-col justify-between rounded-[30px] p-7 shadow-[0_20px_48px_-24px_rgba(17,17,17,0.28)] transition hover:-translate-y-1`}
            >
              <div>
                <span className="inline-flex rounded-full bg-black/12 px-3 py-1 text-[11px] font-extrabold uppercase tracking-wider">
                  {card.tag}
                </span>
                <h3 className="mt-5 text-2xl font-extrabold tracking-tight sm:text-3xl">
                  {card.title}
                </h3>
              </div>
              <p className={`mt-4 max-w-xl text-sm leading-relaxed sm:text-base ${card.muted}`}>
                {card.body}
              </p>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
