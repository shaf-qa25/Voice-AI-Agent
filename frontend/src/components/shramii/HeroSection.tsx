import React from "react";
import { ArrowRight, Play, ShieldCheck, Sparkles, Languages } from "lucide-react";
import { HeroApplianceOrb } from "./Illustrations";

export function HeroSection({ onNavigate }: { onNavigate: (path: string) => void }) {
  return (
    <section
      id="top"
      className="relative overflow-hidden bg-dot-grid pb-16 pt-10 sm:pb-24 sm:pt-16"
    >
      {/* Subtle color glows */}
      <div className="pointer-events-none absolute -left-24 top-12 h-72 w-72 rounded-full bg-[#3158F5]/12 blur-3xl" />
      <div className="pointer-events-none absolute -right-20 top-24 h-72 w-72 rounded-full bg-[#8337ED]/12 blur-3xl" />

      <div className="relative mx-auto grid max-w-6xl items-center gap-12 px-4 sm:px-6 lg:grid-cols-[1.15fr_0.85fr]">
        <div>
          <div className="mb-6 inline-flex flex-wrap items-center gap-2 rounded-full border border-[#111111]/12 bg-white px-3.5 py-1.5 text-xs font-semibold text-[#111111] shadow-sm">
            <span className="inline-flex h-2 w-2 rounded-full bg-[#3158F5]" />
            <span>Bilingual Voice AI • Live V2 Workflow</span>
            <span className="rounded-full bg-[#C8FF18] px-2 py-0.5 text-[10px] font-bold uppercase">
              B4 Step 4
            </span>
          </div>

          <h1 className="text-[2.85rem] font-extrabold leading-[1.03] tracking-[-0.04em] text-[#111111] sm:text-6xl lg:text-[4.35rem]">
            Repair bookings that{" "}
            <span className="font-serif-italic font-normal text-[#3158F5]">
              actually listen
            </span>{" "}
            in Hindi &amp; English.
          </h1>

          <p className="mt-6 max-w-xl text-lg leading-relaxed text-[#57534E] sm:text-xl">
            Shramii confirms visits, captures appliance faults in natural Hinglish, checks
            technician availability deterministically, and escalates urgent hazards straight to a
            human coordinator.
          </p>

          <div className="mt-8 flex flex-wrap items-center gap-3.5">
            <a
              href="/demo"
              onClick={(e) => {
                e.preventDefault();
                onNavigate("/demo");
              }}
              className="inline-flex items-center gap-2 rounded-full bg-[#111111] px-7 py-3.5 text-sm font-bold text-white shadow-lg shadow-[#111111]/15 transition hover:-translate-y-0.5 hover:bg-[#3158F5]"
            >
              Try Live Demo
              <ArrowRight className="h-4 w-4" />
            </a>
            <a
              href="#demo"
              className="inline-flex items-center gap-2 rounded-full border border-[#111111]/15 bg-white px-6 py-3.5 text-sm font-bold text-[#111111] transition hover:-translate-y-0.5 hover:border-[#111111]/35"
            >
              <Play className="h-4 w-4 fill-[#111111]" />
              See Bilingual Demo
            </a>
          </div>

          <div className="mt-8 flex flex-wrap gap-3 text-xs font-semibold text-[#111111]/80">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/90 px-3.5 py-2 ring-1 ring-[#111111]/10">
              <Languages className="h-3.5 w-3.5 text-[#3158F5]" />
              English • Hindi • Hinglish
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/90 px-3.5 py-2 ring-1 ring-[#111111]/10">
              <Sparkles className="h-3.5 w-3.5 text-[#8337ED]" />
              POST /api/v2/workflow/turn
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/90 px-3.5 py-2 ring-1 ring-[#111111]/10">
              <ShieldCheck className="h-3.5 w-3.5 text-[#FF6B2C]" />
              Zero double-bookings
            </span>
          </div>
        </div>

        <div className="relative mx-auto w-full max-w-md lg:max-w-none">
          <div className="animate-float-slow">
            <HeroApplianceOrb className="mx-auto w-full max-w-[460px] drop-shadow-[0_24px_40px_rgba(17,17,17,0.12)]" />
          </div>

          {/* Floating playful badges */}
          <div className="animate-float-delayed absolute -left-2 top-8 hidden rounded-2xl bg-[#C8FF18] px-3.5 py-2 text-xs font-extrabold text-[#111111] shramii-pill-shadow sm:block">
            “AC thanda nahi kar raha”
          </div>
          <div className="animate-float-slow absolute -right-1 bottom-10 hidden rounded-2xl bg-[#3158F5] px-3.5 py-2 text-xs font-extrabold text-white shramii-pill-shadow sm:block">
            Slot 14:00–16:00 ✓
          </div>
        </div>
      </div>
    </section>
  );
}
