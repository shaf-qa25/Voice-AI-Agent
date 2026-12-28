import React from "react";
import { ArrowLeft } from "lucide-react";
import { ShramiiMark } from "./Illustrations";
import { VoiceAgentTester } from "./VoiceAgentTester";

interface DemoPageProps {
  onNavigate: (path: string) => void;
}

export function DemoPage({ onNavigate }: DemoPageProps) {
  return (
    <div className="min-h-screen bg-[#F7F6F3] text-[#111111]">
      <header className="sticky top-0 z-50 border-b border-[#111111]/8 bg-[#F7F6F3]/90 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <a
            href="/"
            onClick={(e) => {
              e.preventDefault();
              onNavigate("/");
            }}
            className="flex items-center gap-2.5"
          >
            <ShramiiMark className="h-9 w-9 shrink-0" />
            <div className="flex items-baseline gap-1.5">
              <span className="text-lg font-extrabold tracking-tight text-[#111111]">
                Shramii
              </span>
              <span className="rounded-full bg-[#C8FF18] px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#111111]">
                Live Demo
              </span>
            </div>
          </a>

          <a
            href="/"
            onClick={(e) => {
              e.preventDefault();
              onNavigate("/");
            }}
            className="inline-flex items-center gap-2 rounded-full border border-[#111111]/15 bg-white px-4 py-2 text-sm font-bold text-[#111111] transition hover:border-[#111111]/40 hover:bg-[#111111] hover:text-white"
          >
            <ArrowLeft className="h-4 w-4" />
            Back to Home
          </a>
        </div>
      </header>

      <main className="pb-16">
        <VoiceAgentTester />
      </main>
    </div>
  );
}
