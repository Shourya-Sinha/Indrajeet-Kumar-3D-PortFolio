"use client";

import React, { useEffect, useRef } from "react";
import gsap from "gsap";
import { ArrowDown, ArrowRight, Braces, Database, Download, Layers3, ShieldCheck, Sparkles } from "lucide-react";
import type { HeroContentDoc, SiteSettingsDoc } from "@/lib/db/types";
import { MagneticButton } from "@/components/ui/MagneticButton";
import { TiltCard3D } from "@/components/ui/TiltCard3D";

export function HeroSection({
  hero,
  settings,
  latestVersion,
}: {
  hero: HeroContentDoc;
  settings: SiteSettingsDoc;
  latestVersion?: string;
}) {
  const contentRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const content = contentRef.current;
    if (!content) return;

    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) return;

    const ctx = gsap.context(() => {
      gsap.fromTo(
        content.querySelectorAll("[data-hero-reveal]"),
        { y: 34, z: -40, rotateX: 12, opacity: 0, transformPerspective: 1200 },
        {
          y: 0,
          z: 0,
          rotateX: 0,
          opacity: 1,
          stagger: 0.09,
          duration: 0.9,
          ease: "power3.out",
          clearProps: "transform",
        }
      );

    }, contentRef);

    return () => ctx.revert();
  }, []);

  return (
    <section
      id="hero"
      className="perspective-1600 relative flex min-h-screen items-center overflow-hidden pt-28 pb-20"
    >
      {/* Background volumetric glows */}
      <div className="pointer-events-none absolute -left-32 top-16 h-96 w-96 rounded-full bg-cyan-500/12 blur-[130px]" />
      <div className="pointer-events-none absolute -right-24 bottom-12 h-[28rem] w-[28rem] rounded-full bg-violet-600/14 blur-[150px]" />

      <div
        ref={contentRef}
        className="relative z-10 mx-auto grid w-full max-w-7xl items-center gap-10 px-4 sm:px-6 lg:grid-cols-12 lg:px-8"
      >
        {/* Left: Crisp Hero Identity, Headline & 3D CTAs */}
        <div className="lg:col-span-6">
          <div
            data-hero-reveal
            className="mb-6 inline-flex items-center gap-2.5 rounded-full border border-emerald-400/30 bg-emerald-400/10 px-4 py-1.5 text-[11px] font-semibold uppercase tracking-[0.18em] text-emerald-300 shadow-[0_6px_20px_rgba(16,185,129,0.18)] backdrop-blur-md"
          >
            <span className="h-2 w-2 animate-pulse rounded-full bg-emerald-400 shadow-[0_0_10px_#10b981]" />
            {settings.availableForHire ? settings.availabilityStatus : hero.badgeText}
          </div>

          <div data-hero-reveal className="space-y-1.5">
            <div className="font-cyber text-base font-bold tracking-[0.22em] text-cyan-300 sm:text-lg">
              {hero.primaryName}
              <span className="ml-2.5 font-mono text-xs font-medium tracking-[0.16em] text-slate-300 sm:text-sm">
                ({hero.alternateName})
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs font-medium text-slate-300 sm:text-sm">
              {hero.roles.map((r, i) => (
                <React.Fragment key={r}>
                  {i > 0 && <span className="text-cyan-400/60">|</span>}
                  <span>{r}</span>
                </React.Fragment>
              ))}
            </div>
          </div>

          <h1
            data-hero-reveal
            className="mt-6 font-display text-4xl font-bold leading-[1.05] tracking-tight text-white sm:text-5xl lg:text-[4rem]"
          >
            <span className="cyber-text-gradient">{hero.headline}</span>
          </h1>

          <p
            data-hero-reveal
            className="mt-6 max-w-xl text-base leading-relaxed text-slate-300/90 sm:text-lg"
          >
            {hero.subheading}
          </p>

          <div data-hero-reveal className="mt-8 flex flex-wrap items-center gap-3.5">
            <MagneticButton href="#projects" variant="primary">
              <Sparkles className="h-4 w-4" />
              {hero.primaryCtaLabel}
              <ArrowRight className="h-4 w-4" />
            </MagneticButton>

            <MagneticButton href="#contact" variant="secondary">
              {hero.secondaryCtaLabel}
            </MagneticButton>

            <MagneticButton
              href={`/api/public/resume/download/${encodeURIComponent(latestVersion || "v1.0")}/pdf`}
              variant="ghost"
              download
            >
              <Download className="h-4 w-4 text-cyan-300" />
              {hero.resumeCtaLabel} ({latestVersion || "v1.0"})
            </MagneticButton>
          </div>

          {/* Compact 4-Tile 3D Telemetry Strip */}
          <div data-hero-reveal className="mt-8 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[
              { value: "5+ Yrs", label: "Full-Stack", color: "text-cyan-300" },
              { value: "9.4 / 10", label: "MCA AppSec", color: "text-violet-300" },
              { value: "17", label: "Capabilities", color: "text-emerald-300" },
              { value: "8 Live", label: "Flagships", color: "text-sky-300" },
            ].map((item) => (
              <TiltCard3D key={item.label} maxTilt={12} depth={16}>
                <div className="glass-panel glass-panel-hover preserve-3d rounded-2xl px-3.5 py-3">
                  <div className={`depth-z-2 font-display text-lg font-bold ${item.color}`}>
                    {item.value}
                  </div>
                  <div className="depth-z-1 text-[11px] font-medium text-slate-400">
                    {item.label}
                  </div>
                </div>
              </TiltCard3D>
            ))}
          </div>
        </div>

        {/* Right: Interactive stack constellation — the shared page canvas provides the atmosphere. */}
        <div data-hero-reveal className="lg:col-span-6">
          <div className="holo-border-glow glass-panel relative min-h-[380px] overflow-hidden rounded-3xl border border-cyan-400/20 bg-[#070b12]/45 p-5 backdrop-blur-sm sm:min-h-[480px] sm:p-7 lg:min-h-[520px]">
            <div aria-hidden="true" className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_50%_44%,rgba(34,211,238,0.1),transparent_42%),linear-gradient(155deg,rgba(147,51,234,0.045),transparent_50%)]" />
            <div className="relative z-10 flex items-center justify-between gap-3">
              <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-slate-400">Portfolio / system map</span>
              <span className="inline-flex items-center gap-2 rounded-full border border-emerald-300/20 bg-emerald-300/[0.06] px-3 py-1.5 font-mono text-[10px] uppercase tracking-wider text-emerald-200">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-300" />
                Available
              </span>
            </div>

            <div className="relative mx-auto mt-8 flex h-[230px] max-w-[430px] items-center justify-center sm:mt-12 sm:h-[285px]">
              <div aria-hidden="true" className="absolute h-[190px] w-[190px] rounded-full border border-cyan-100/15 sm:h-[250px] sm:w-[250px] motion-safe:animate-[spin_50s_linear_infinite]" />
              <div aria-hidden="true" className="absolute h-[155px] w-[255px] rotate-[27deg] rounded-[50%] border border-violet-200/20 sm:h-[205px] sm:w-[340px] motion-safe:animate-[spin_68s_linear_infinite_reverse]" />
              <div aria-hidden="true" className="absolute h-[130px] w-[130px] rounded-full bg-cyan-300/[0.07] blur-2xl sm:h-[170px] sm:w-[170px]" />
              <div className="relative z-10 flex h-24 w-24 items-center justify-center rounded-[28px] border border-cyan-100/20 bg-[#0b121b]/85 text-cyan-100 shadow-[0_0_70px_rgba(34,211,238,0.16)] backdrop-blur-xl transition duration-500 hover:scale-105 hover:border-cyan-100/50 sm:h-28 sm:w-28">
                <Braces className="h-10 w-10 sm:h-12 sm:w-12" strokeWidth={1.25} aria-hidden="true" />
              </div>

              <a href="#expertise" className="absolute left-[2%] top-[16%] inline-flex items-center gap-2 rounded-xl border border-white/10 bg-[#090d15]/85 px-3 py-2 text-xs font-medium text-slate-200 shadow-lg backdrop-blur-xl transition hover:-translate-y-1 hover:border-cyan-300/35 hover:text-cyan-100 sm:left-[5%]">
                <Layers3 className="h-4 w-4 text-cyan-300" aria-hidden="true" /> Engineering
              </a>
              <a href="#projects" className="absolute right-[0%] top-[22%] inline-flex items-center gap-2 rounded-xl border border-white/10 bg-[#090d15]/85 px-3 py-2 text-xs font-medium text-slate-200 shadow-lg backdrop-blur-xl transition hover:-translate-y-1 hover:border-violet-300/35 hover:text-violet-100 sm:right-[3%]">
                <Database className="h-4 w-4 text-violet-300" aria-hidden="true" /> Products
              </a>
              <a href="#expertise" className="absolute bottom-[11%] left-1/2 inline-flex -translate-x-1/2 items-center gap-2 rounded-xl border border-white/10 bg-[#090d15]/85 px-3 py-2 text-xs font-medium text-slate-200 shadow-lg backdrop-blur-xl transition hover:-translate-y-1 hover:border-emerald-300/35 hover:text-emerald-100">
                <ShieldCheck className="h-4 w-4 text-emerald-300" aria-hidden="true" /> Security by design
              </a>
            </div>

            <div className="relative z-10 mt-5 flex flex-wrap items-center justify-center gap-2 border-t border-white/[0.08] pt-4">
              {["React", "TypeScript", "Node.js", "Python", "Cloud"].map((technology) => (
                <a key={technology} href="#expertise" className="rounded-full border border-white/[0.09] bg-white/[0.025] px-3 py-1.5 font-mono text-[10px] text-slate-400 transition hover:border-cyan-300/25 hover:bg-cyan-300/[0.06] hover:text-cyan-100">
                  {technology}
                </a>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Animated Scroll Indicator */}
      <a
        href="#about"
        aria-label="Scroll to About section"
        className="absolute bottom-6 left-1/2 z-10 flex -translate-x-1/2 flex-col items-center gap-1.5 text-[11px] uppercase tracking-[0.25em] text-slate-400 transition hover:text-cyan-300"
      >
        <span>Scroll</span>
        <span className="flex h-8 w-5 items-start justify-center rounded-full border border-white/25 p-1">
          <ArrowDown className="h-3 w-3 animate-bounce text-cyan-300" />
        </span>
      </a>
    </section>
  );
}
