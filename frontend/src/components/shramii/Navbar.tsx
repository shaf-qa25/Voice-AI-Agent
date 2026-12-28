import React, { useState } from "react";
import { Menu, X, ArrowUpRight } from "lucide-react";
import { ShramiiMark } from "./Illustrations";

const NAV_LINKS = [
  { label: "Demo", href: "#demo" },
  { label: "How It Works", href: "#how-it-works" },
  { label: "Features", href: "#features" },
  { label: "FAQ", href: "#faq" },
];

export function Navbar({ onNavigate }: { onNavigate: (path: string) => void }) {
  const [mobileOpen, setMobileOpen] = useState(false);

  const handleGoDemo = (e: React.MouseEvent) => {
    e.preventDefault();
    setMobileOpen(false);
    onNavigate("/demo");
  };

  return (
    <header className="sticky top-0 z-50 border-b border-[#111111]/8 bg-[#F7F6F3]/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3.5 sm:px-6">
        <a href="#top" className="flex items-center gap-2.5">
          <ShramiiMark className="h-9 w-9 shrink-0" />
          <div className="flex items-baseline gap-1.5">
            <span className="text-lg font-extrabold tracking-tight text-[#111111]">
              Shramii
            </span>
            <span className="rounded-full bg-[#C8FF18] px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#111111]">
              Voice AI
            </span>
          </div>
        </a>

        <nav className="hidden items-center gap-1 rounded-full border border-[#111111]/10 bg-white/80 p-1 md:flex">
          {NAV_LINKS.map((link) => (
            <a
              key={link.href}
              href={link.href}
              className="rounded-full px-3.5 py-1.5 text-sm font-medium text-[#111111]/75 transition hover:bg-[#F7F6F3] hover:text-[#111111]"
            >
              {link.label}
            </a>
          ))}
        </nav>

        <div className="flex items-center gap-2">
          <a
            href="/demo"
            onClick={handleGoDemo}
            className="hidden items-center gap-1.5 rounded-full bg-[#111111] px-4 py-2 text-sm font-semibold text-white transition hover:bg-[#3158F5] sm:inline-flex"
          >
            Try Live Demo
            <ArrowUpRight className="h-4 w-4" />
          </a>

          <button
            type="button"
            onClick={() => setMobileOpen((prev) => !prev)}
            className="inline-flex h-10 w-10 items-center justify-center rounded-full border border-[#111111]/12 bg-white text-[#111111] md:hidden"
            aria-label="Toggle navigation menu"
            aria-expanded={mobileOpen}
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>

      {mobileOpen && (
        <div className="border-t border-[#111111]/8 bg-[#F7F6F3] px-4 pb-5 pt-3 md:hidden">
          <div className="flex flex-col gap-1">
            {NAV_LINKS.map((link) => (
              <a
                key={link.href}
                href={link.href}
                onClick={() => setMobileOpen(false)}
                className="rounded-2xl px-4 py-3 text-base font-semibold text-[#111111] transition hover:bg-white"
              >
                {link.label}
              </a>
            ))}
            <a
              href="/demo"
              onClick={handleGoDemo}
              className="mt-2 inline-flex items-center justify-center gap-2 rounded-full bg-[#111111] px-5 py-3 text-sm font-semibold text-white"
            >
              Try Live Demo
              <ArrowUpRight className="h-4 w-4" />
            </a>
          </div>
        </div>
      )}
    </header>
  );
}
