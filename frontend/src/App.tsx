import React, { useEffect, useState } from "react";
import { Navbar } from "./components/shramii/Navbar";
import { HeroSection } from "./components/shramii/HeroSection";
import { ProductDemoSection } from "./components/shramii/ProductDemoSection";
import { HowItWorksSection } from "./components/shramii/HowItWorksSection";
import { FeatureCardsSection } from "./components/shramii/FeatureCardsSection";
import { BookingStatusExamples } from "./components/shramii/BookingStatusExamples";
import { FaqSection } from "./components/shramii/FaqSection";
import { FooterSection } from "./components/shramii/FooterSection";
import { DemoPage } from "./components/shramii/DemoPage";

function normalizePath(pathname: string): string {
  const cleaned = pathname.replace(/\/+$/, "");
  return cleaned === "/demo" ? "/demo" : "/";
}

export default function App() {
  const [path, setPath] = useState<string>(() =>
    normalizePath(window.location.pathname)
  );

  useEffect(() => {
    const handlePopState = () => {
      setPath(normalizePath(window.location.pathname));
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  const navigate = (nextPath: string) => {
    const target = normalizePath(nextPath);
    if (target !== window.location.pathname) {
      window.history.pushState({}, "", target);
    }
    setPath(target);
    window.scrollTo({ top: 0, behavior: "auto" });
  };

  if (path === "/demo") {
    return <DemoPage onNavigate={navigate} />;
  }

  return (
    <div className="min-h-screen bg-[#F7F6F3] text-[#111111]">
      <Navbar onNavigate={navigate} />
      <main>
        <HeroSection onNavigate={navigate} />
        <ProductDemoSection onNavigate={navigate} />
        <HowItWorksSection />
        <FeatureCardsSection />
        <BookingStatusExamples />
        <FaqSection />
      </main>
      <FooterSection onNavigate={navigate} />
    </div>
  );
}
