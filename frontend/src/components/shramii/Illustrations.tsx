import React from "react";

export function ShramiiMark({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 40 40"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <rect width="40" height="40" rx="12" fill="#111111" />
      <rect x="9" y="15" width="4" height="10" rx="2" fill="#C8FF18" />
      <rect x="15" y="10" width="4" height="20" rx="2" fill="#3158F5" />
      <rect x="21" y="13" width="4" height="14" rx="2" fill="#06B6D4" />
      <rect x="27" y="17" width="4" height="6" rx="2" fill="#FF6B2C" />
    </svg>
  );
}

export function HeroApplianceOrb({ className = "w-full max-w-md" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 460 390"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      role="img"
      aria-label="Original illustration of Shramii Voice AI assisting with home appliance repairs"
    >
      {/* Background soft card halo */}
      <rect x="22" y="22" width="416" height="346" rx="40" fill="#FFFFFF" stroke="#111111" strokeOpacity="0.08" strokeWidth="1.5" />
      <circle cx="230" cy="195" r="126" fill="#3158F5" fillOpacity="0.07" />
      <circle cx="230" cy="195" r="90" fill="#8337ED" fillOpacity="0.08" />

      {/* Center Voice Orb */}
      <circle cx="230" cy="195" r="64" fill="#111111" />
      <circle cx="230" cy="195" r="56" fill="url(#shramiiOrbGrad)" />
      {/* Soundwave bars inside orb */}
      <rect x="198" y="183" width="8" height="24" rx="4" fill="#C8FF18" />
      <rect x="212" y="168" width="8" height="54" rx="4" fill="#FFFFFF" />
      <rect x="226" y="159" width="8" height="72" rx="4" fill="#C8FF18" />
      <rect x="240" y="174" width="8" height="42" rx="4" fill="#FFFFFF" />
      <rect x="254" y="186" width="8" height="18" rx="4" fill="#06B6D4" />

      {/* Orbit arcs */}
      <path d="M98 158C108 118 140 88 182 78" stroke="#3158F5" strokeWidth="2.5" strokeDasharray="6 6" strokeLinecap="round" />
      <path d="M278 312C320 302 352 272 362 232" stroke="#FF6B2C" strokeWidth="2.5" strokeDasharray="6 6" strokeLinecap="round" />

      {/* Split AC Card (Top Left) */}
      <g transform="translate(46 58)">
        <rect width="128" height="66" rx="18" fill="#F7F6F3" stroke="#111111" strokeOpacity="0.1" strokeWidth="1.5" />
        <rect x="16" y="16" width="96" height="26" rx="6" fill="#FFFFFF" stroke="#111111" strokeWidth="2" />
        <line x1="28" y1="34" x2="100" y2="34" stroke="#3158F5" strokeWidth="2.5" strokeLinecap="round" />
        <circle cx="96" cy="24" r="2.5" fill="#06B6D4" />
        <path d="M36 48C33 52 33 55 36 58" stroke="#06B6D4" strokeWidth="2" strokeLinecap="round" />
        <path d="M56 48C53 52 53 55 56 58" stroke="#3158F5" strokeWidth="2" strokeLinecap="round" />
        <path d="M76 48C73 52 73 55 76 58" stroke="#06B6D4" strokeWidth="2" strokeLinecap="round" />
      </g>

      {/* Washing Machine Card (Bottom Left) */}
      <g transform="translate(48 258)">
        <rect width="98" height="84" rx="20" fill="#C8FF18" stroke="#111111" strokeOpacity="0.12" strokeWidth="1.5" />
        <rect x="24" y="12" width="50" height="60" rx="10" fill="#FFFFFF" stroke="#111111" strokeWidth="2" />
        <line x1="24" y1="24" x2="74" y2="24" stroke="#111111" strokeWidth="1.5" />
        <circle cx="34" cy="18" r="2" fill="#FF6B2C" />
        <circle cx="42" cy="18" r="2" fill="#3158F5" />
        <circle cx="49" cy="48" r="16" fill="#06B6D4" fillOpacity="0.22" stroke="#111111" strokeWidth="2" />
        <path d="M38 49C43 44 51 54 60 47" stroke="#3158F5" strokeWidth="2.2" strokeLinecap="round" />
      </g>

      {/* Fridge Card (Top Right) */}
      <g transform="translate(314 54)">
        <rect width="98" height="94" rx="20" fill="#8337ED" />
        <rect x="27" y="14" width="44" height="66" rx="8" fill="#FFFFFF" stroke="#111111" strokeWidth="2" />
        <line x1="27" y1="40" x2="71" y2="40" stroke="#111111" strokeWidth="2" />
        <line x1="35" y1="24" x2="35" y2="33" stroke="#8337ED" strokeWidth="3" strokeLinecap="round" />
        <line x1="35" y1="48" x2="35" y2="62" stroke="#3158F5" strokeWidth="3" strokeLinecap="round" />
      </g>

      {/* Bilingual Call Pill (Bottom Right) */}
      <g transform="translate(268 278)">
        <rect width="146" height="58" rx="18" fill="#111111" />
        <circle cx="24" cy="29" r="10" fill="#FF6B2C" />
        <path d="M21 29L23.5 31.5L28 26.5" stroke="#FFFFFF" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        <rect x="42" y="18" width="66" height="8" rx="4" fill="#FFFFFF" />
        <rect x="42" y="32" width="84" height="7" rx="3.5" fill="#C8FF18" fillOpacity="0.9" />
      </g>

      <defs>
        <linearGradient id="shramiiOrbGrad" x1="174" y1="139" x2="286" y2="251" gradientUnits="userSpaceOnUse">
          <stop stopColor="#3158F5" />
          <stop offset="1" stopColor="#8337ED" />
        </linearGradient>
      </defs>
    </svg>
  );
}

export function SmallApplianceIcon({
  kind,
  className = "h-10 w-10",
}: {
  kind: "ac" | "washer" | "fridge" | "shield";
  className?: string;
}) {
  if (kind === "ac") {
    return (
      <svg viewBox="0 0 40 40" fill="none" className={className} aria-hidden="true">
        <rect x="4" y="9" width="32" height="16" rx="5" fill="#FFFFFF" stroke="#111111" strokeWidth="2" />
        <line x1="10" y1="19" x2="30" y2="19" stroke="#3158F5" strokeWidth="2.2" strokeLinecap="round" />
        <circle cx="29" cy="14" r="1.8" fill="#06B6D4" />
        <path d="M13 28C11.5 30.5 11.5 32 13 33.5" stroke="#111111" strokeWidth="1.8" strokeLinecap="round" />
        <path d="M20 28C18.5 30.5 18.5 32 20 33.5" stroke="#111111" strokeWidth="1.8" strokeLinecap="round" />
        <path d="M27 28C25.5 30.5 25.5 32 27 33.5" stroke="#111111" strokeWidth="1.8" strokeLinecap="round" />
      </svg>
    );
  }
  if (kind === "washer") {
    return (
      <svg viewBox="0 0 40 40" fill="none" className={className} aria-hidden="true">
        <rect x="8" y="4" width="24" height="32" rx="5" fill="#FFFFFF" stroke="#111111" strokeWidth="2" />
        <line x1="8" y1="12" x2="32" y2="12" stroke="#111111" strokeWidth="1.8" />
        <circle cx="20" cy="24" r="7.5" fill="#06B6D4" fillOpacity="0.25" stroke="#111111" strokeWidth="2" />
        <circle cx="13.5" cy="8" r="1.5" fill="#FF6B2C" />
      </svg>
    );
  }
  if (kind === "fridge") {
    return (
      <svg viewBox="0 0 40 40" fill="none" className={className} aria-hidden="true">
        <rect x="10" y="4" width="20" height="32" rx="5" fill="#FFFFFF" stroke="#111111" strokeWidth="2" />
        <line x1="10" y1="16" x2="30" y2="16" stroke="#111111" strokeWidth="2" />
        <line x1="14.5" y1="9" x2="14.5" y2="12.5" stroke="#8337ED" strokeWidth="2.4" strokeLinecap="round" />
        <line x1="14.5" y1="20" x2="14.5" y2="27" stroke="#3158F5" strokeWidth="2.4" strokeLinecap="round" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 40 40" fill="none" className={className} aria-hidden="true">
      <path
        d="M20 5L32 10V19C32 26.5 26.8 32.5 20 35C13.2 32.5 8 26.5 8 19V10L20 5Z"
        fill="#FFFFFF"
        stroke="#111111"
        strokeWidth="2"
        strokeLinejoin="round"
      />
      <path d="M15 20L18.5 23.5L25.5 16.5" stroke="#FF6B2C" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
