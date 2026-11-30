"use client";

import React, { useEffect, useRef, useState } from "react";
import { StudioNavbar } from "./StudioNavbar";
import { StudioHero } from "./StudioHero";
import { StudioProjects } from "./StudioProjects";
import { StudioServices } from "./StudioServices";
import { StudioAbout } from "./StudioAbout";
import { StudioCertificates } from "./StudioCertificates";
import { StudioContact } from "./StudioContact";
import { StudioFooter } from "./StudioFooter";
import { Hairline } from "./ui";
import type {
  StudioCertificateCard,
  StudioContactInfo,
  StudioProjectCard,
  TechGroup,
} from "./data";

/** Short, non-blocking preloader (max ~900ms, skipped for reduced motion). */
function StudioPreloader() {
  const [done, setDone] = useState(false);
  const [progress, setProgress] = useState(0);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setDone(true);
      return;
    }
    const start = performance.now();
    let raf = 0;
    const tick = (now: number) => {
      const elapsed = now - start;
      setProgress(Math.min(100, Math.round((elapsed / 850) * 100)));
      if (elapsed < 850) {
        raf = requestAnimationFrame(tick);
      } else {
        setDone(true);
      }
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, []);

  if (done) return null;

  return (
    <div
      aria-hidden="true"
      className="fixed inset-0 z-[100] flex flex-col items-center justify-center gap-5 bg-[#07090D]"
    >
      <span className="flex h-14 w-14 items-center justify-center rounded-2xl border border-cyan-300/30 bg-gradient-to-br from-cyan-400/15 to-violet-500/15 font-display text-lg font-bold text-cyan-200">
        SS
      </span>
      <div className="h-1 w-48 overflow-hidden rounded-full bg-white/10">
        <div
          className="h-full rounded-full bg-gradient-to-r from-cyan-400 to-violet-400 transition-[width] duration-100"
          style={{ width: `${progress}%` }}
        />
      </div>
      <p className="font-mono text-[11px] uppercase tracking-[0.24em] text-slate-500">
        Shourya Sinha · Loading studio
      </p>
    </div>
  );
}

/** Subtle desktop cursor glow (disabled on touch / reduced motion). */
function CursorGlow() {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (window.matchMedia("(hover: none)").matches) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const el = ref.current;
    if (!el) return;
    let raf = 0;
    let tx = window.innerWidth / 2;
    let ty = window.innerHeight / 3;
    let x = tx;
    let y = ty;
    const onMove = (e: MouseEvent) => {
      tx = e.clientX;
      ty = e.clientY;
    };
    const loop = () => {
      x += (tx - x) * 0.08;
      y += (ty - y) * 0.08;
      el.style.transform = `translate(${x - 300}px, ${y - 300}px)`;
      raf = requestAnimationFrame(loop);
    };
    window.addEventListener("mousemove", onMove, { passive: true });
    raf = requestAnimationFrame(loop);
    return () => {
      window.removeEventListener("mousemove", onMove);
      cancelAnimationFrame(raf);
    };
  }, []);

  return (
    <div
      ref={ref}
      aria-hidden="true"
      className="pointer-events-none fixed left-0 top-0 z-[1] h-[600px] w-[600px] rounded-full bg-[radial-gradient(circle,rgba(34,211,238,0.045),rgba(139,92,246,0.03)_45%,transparent_70%)] will-change-transform"
    />
  );
}

export interface StudioPageData {
  projects: StudioProjectCard[];
  certificates: StudioCertificateCard[];
  techStack: TechGroup[];
  contact: StudioContactInfo;
}

export function StudioPageClient({ data }: { data: StudioPageData }) {
  const [selectedService, setSelectedService] = useState<string | undefined>();

  const handleSelectService = (title: string) => {
    setSelectedService(title);
    document.getElementById("contact")?.scrollIntoView({ behavior: "smooth" });
  };

  return (
    <div className="relative min-h-screen bg-[#07090D] text-slate-100">
      <StudioPreloader />
      <CursorGlow />
      <StudioNavbar />
      <main className="relative z-[2]">
        <StudioHero contact={data.contact} />
        <Hairline />
        <StudioProjects projects={data.projects} />
        <Hairline />
        <StudioServices onSelectService={handleSelectService} />
        <Hairline />
        <StudioAbout techStack={data.techStack} />
        <Hairline />
        <StudioCertificates certificates={data.certificates} />
        <Hairline />
        <StudioContact contact={data.contact} preselectedService={selectedService} />
      </main>
      <StudioFooter contact={data.contact} />
    </div>
  );
}
