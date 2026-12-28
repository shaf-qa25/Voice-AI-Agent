import React from "react";
import { ArrowUpRight } from "lucide-react";
import { ShramiiMark } from "./Illustrations";

export function FooterSection({ onNavigate }: { onNavigate: (path: string) => void }) {
  return (
    <footer className="pb-12 pt-8">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="relative overflow-hidden rounded-[36px] bg-[#111111] px-8 py-14 text-white sm:px-14 sm:py-16">
          <div className="pointer-events-none absolute -right-16 -top-16 h-64 w-64 rounded-full bg-[#3158F5]/35 blur-3xl" />
          <div className="pointer-events-none absolute -bottom-20 left-12 h-64 w-64 rounded-full bg-[#8337ED]/30 blur-3xl" />

          <div className="relative flex flex-col items-start justify-between gap-8 lg:flex-row lg:items-center">
            <div className="max-w-xl">
              <span className="inline-flex rounded-full bg-[#C8FF18] px-3 py-1 text-xs font-extrabold uppercase tracking-wider text-[#111111]">
                Ready to verify
              </span>
              <h2 className="mt-4 text-3xl font-extrabold tracking-[-0.03em] sm:text-5xl">
                Run a real bilingual turn{" "}
                <span className="font-serif-italic font-normal text-[#C8FF18]">
                  right now.
                </span>
              </h2>
              <p className="mt-3 text-base text-white/70">
                Connected directly to FastAPI <code className="text-white">POST /api/v2/workflow/turn</code>{" "}
                with persistent session IDs and zero mocked responses.
              </p>
            </div>

            <a
              href="/demo"
              onClick={(e) => {
                e.preventDefault();
                onNavigate("/demo");
              }}
              className="inline-flex shrink-0 items-center gap-2 rounded-full bg-[#C8FF18] px-7 py-4 text-sm font-extrabold text-[#111111] transition hover:-translate-y-0.5 hover:bg-white"
            >
              Try Live Demo
              <ArrowUpRight className="h-4 w-4" />
            </a>
          </div>
        </div>

        <div className="mt-10 flex flex-col items-center justify-between gap-4 border-t border-[#111111]/10 pt-6 text-sm text-[#57534E] sm:flex-row">
          <div className="flex items-center gap-2.5">
            <ShramiiMark className="h-7 w-7" />
            <span className="font-extrabold text-[#111111]">Shramii Voice AI</span>
            <span className="text-xs">• Home Appliance Repair Automation</span>
          </div>
          <div className="flex flex-wrap items-center gap-5 font-medium">
            <a href="#demo" className="hover:text-[#111111]">
              Demo
            </a>
            <a href="#how-it-works" className="hover:text-[#111111]">
              Workflow
            </a>
            <a
              href="/demo"
              onClick={(e) => {
                e.preventDefault();
                onNavigate("/demo");
              }}
              className="hover:text-[#111111]"
            >
              Live Demo
            </a>
            <a href="#faq" className="hover:text-[#111111]">
              FAQ
            </a>
          </div>
        </div>
      </div>
    </footer>
  );
}
