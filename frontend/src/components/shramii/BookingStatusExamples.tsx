import React from "react";
import { STATUS_EXAMPLES } from "../../data/landingContent";

export function BookingStatusExamples() {
  return (
    <section id="statuses" className="py-16 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="max-w-2xl">
          <p className="mb-3 inline-flex rounded-full bg-[#06B6D4]/15 px-3 py-1 text-xs font-extrabold uppercase tracking-wider text-[#0e7490]">
            Booking Outcomes
          </p>
          <h2 className="text-3xl font-extrabold tracking-[-0.03em] text-[#111111] sm:text-5xl">
            Clear outcomes for{" "}
            <span className="font-serif-italic font-normal text-[#3158F5]">
              every possible turn.
            </span>
          </h2>
          <p className="mt-4 text-base text-[#57534E]">
            Illustrative examples of the structured decision states returned by the Decision Agent.
          </p>
        </div>

        <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {STATUS_EXAMPLES.map((item) => (
            <div
              key={item.badge}
              className="shramii-card flex flex-col justify-between rounded-[26px] p-6 transition hover:-translate-y-1"
            >
              <div>
                <span
                  className={`inline-flex rounded-full px-3 py-1 text-[11px] font-extrabold tracking-wide ${item.badgeClass}`}
                >
                  {item.badge}
                </span>
                <h3 className="mt-4 text-lg font-extrabold text-[#111111]">
                  {item.appliance}
                </h3>
                <p className="mt-1 text-xs font-bold text-[#3158F5]">{item.slot}</p>
                <p className="mt-3 text-sm leading-relaxed text-[#57534E]">
                  {item.summary}
                </p>
              </div>
              <div className="mt-5 border-t border-[#111111]/8 pt-3 text-xs font-semibold text-[#111111]/75">
                {item.tech}
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
