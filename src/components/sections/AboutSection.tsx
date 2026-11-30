"use client";

import React, { useEffect, useRef } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { ArrowUpRight, Download, GraduationCap, MapPin, ShieldCheck } from "lucide-react";
import type { AboutContentDoc, ProfessionalProfileDoc } from "@/lib/db/types";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { TiltCard3D } from "@/components/ui/TiltCard3D";
import { Section3DReveal } from "@/components/ui/Section3DReveal";

gsap.registerPlugin(ScrollTrigger);

const ParticlePortrait = dynamic(
  () => import("@/components/ParticlePortrait").then((module) => module.ParticlePortrait),
  {
    ssr: false,
    loading: () => (
      <div className="absolute inset-0 flex items-center justify-center">
        <span className="h-8 w-8 animate-spin rounded-full border-2 border-cyan-200/20 border-t-cyan-200" />
      </div>
    ),
  }
);

export function AboutSection({
  about,
  profile,
  latestVersion,
}: {
  about: AboutContentDoc;
  profile: ProfessionalProfileDoc;
  latestVersion?: string;
}) {
  const sectionRef = useRef<HTMLElement>(null);
  const revealProgressRef = useRef(0);
  const portraitScrollProgressRef = useRef(0);

  useEffect(() => {
    const section = sectionRef.current;
    if (!section) return;

    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      revealProgressRef.current = 1;
      return;
    }

    const revealTrigger = ScrollTrigger.create({
      trigger: section,
      start: "top 86%",
      end: "top 42%",
      scrub: 0.7,
      onUpdate: (self) => {
        revealProgressRef.current = self.progress;
      },
      onRefresh: (self) => {
        revealProgressRef.current = self.progress;
      },
    });

    return () => revealTrigger.kill();
  }, []);

  return (
    <section ref={sectionRef} id="about" className="relative py-24 sm:py-32">
      <Section3DReveal className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeader
          eyebrow="About Indrajeet Kumar (Shourya Sinha)"
          title={about.headline}
          subtitle={about.educationHighlight}
        />

        <div className="mt-14 grid items-center gap-10 lg:grid-cols-12">
          {/* Real-photo particle portrait assembles as this section scrolls into view. */}
          <div data-3d-card className="lg:col-span-5">
            <TiltCard3D maxTilt={7} depth={14} glowAccent="cyan">
              <div className="holo-border-glow glass-panel glass-panel-hover preserve-3d relative rounded-3xl p-3">
                <div className="relative aspect-[4/5] overflow-hidden rounded-2xl bg-[#07090d]">
                  <div aria-hidden="true" className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_50%_36%,rgba(34,211,238,0.12),transparent_46%),linear-gradient(180deg,#090d14,#05070b)]" />
                  <ParticlePortrait
                    scrollProgressRef={portraitScrollProgressRef}
                    revealProgressRef={revealProgressRef}
                    showModeControls={false}
                    showHints={false}
                  />
                  <div className="pointer-events-none absolute inset-x-4 top-4 z-10 flex items-center justify-between gap-2">
                    <span className="rounded-full border border-white/12 bg-black/45 px-3 py-1.5 font-mono text-[9px] uppercase tracking-[0.18em] text-slate-300 backdrop-blur-md">
                      Photographic particle study
                    </span>
                    <span className="rounded-full border border-cyan-300/20 bg-cyan-300/[0.08] px-3 py-1.5 font-mono text-[9px] uppercase tracking-wider text-cyan-100 backdrop-blur-md">
                      Scroll to assemble
                    </span>
                  </div>
                  <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 bottom-0 z-10 h-32 bg-gradient-to-t from-[#050608]/90 via-[#050608]/25 to-transparent" />
                </div>
                <div className="depth-z-2 pointer-events-none absolute bottom-6 left-6 right-6 z-20 flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-white/20 bg-black/70 px-3 py-1 text-xs text-slate-200 shadow-lg backdrop-blur-md">
                    <MapPin className="h-3.5 w-3.5 text-cyan-300" />
                    {profile.location}
                  </span>
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-400/40 bg-cyan-400/15 px-3 py-1 text-xs font-medium text-cyan-200 shadow-lg backdrop-blur-md">
                    <GraduationCap className="h-3.5 w-3.5" />
                    {about.yearsExperience}
                  </span>
                </div>
              </div>
            </TiltCard3D>
          </div>

          {/* Floating 3D Glass Biography & Verified Metrics */}
          <div className="space-y-6 lg:col-span-7">
            <div data-3d-card>
              <TiltCard3D maxTilt={5} depth={16}>
                <div className="glass-panel glass-panel-hover preserve-3d rounded-3xl p-6 sm:p-8">
                  <p className="depth-z-1 text-base leading-relaxed text-slate-200">
                    {profile.summary || about.summary}
                  </p>
                  <p className="mt-4 text-sm leading-relaxed text-slate-400">{about.careerGoals}</p>

                  <div className="depth-z-1 mt-6 grid gap-2.5 sm:grid-cols-2">
                    {about.specialties.map((spec) => (
                      <div
                        key={spec}
                        className="flex items-start gap-2.5 rounded-xl border border-white/10 bg-white/[0.03] px-3.5 py-2.5 text-xs text-slate-200 transition hover:border-cyan-400/35"
                      >
                        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-cyan-300" />
                        <span>{spec}</span>
                      </div>
                    ))}
                  </div>

                  <div className="depth-z-2 mt-6 flex flex-wrap items-center gap-3 border-t border-white/10 pt-5">
                    <a
                      href={`/api/public/resume/download/${encodeURIComponent(latestVersion || "v1.0")}/pdf`}
                      download
                      className="inline-flex items-center gap-2 rounded-full bg-cyan-400 px-5 py-2.5 text-xs font-bold text-slate-950 shadow-[0_4px_0_rgba(14,116,144,0.7)] transition hover:-translate-y-0.5 hover:bg-cyan-300"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download Resume ({latestVersion || "v1.0"})
                    </a>
                    <Link
                      href="/resume"
                      className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/5 px-4 py-2.5 text-xs font-semibold text-slate-200 transition hover:-translate-y-0.5 hover:border-cyan-400/40"
                    >
                      Open Resume Archive <ArrowUpRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>
                </div>
              </TiltCard3D>
            </div>

            <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-4">
              {about.stats.map((st) => (
                <div key={st.label} data-3d-card>
                  <TiltCard3D maxTilt={13} depth={22}>
                    <div className="glass-panel glass-panel-hover preserve-3d h-full rounded-2xl p-4">
                      <div className="depth-z-2 font-display text-2xl font-bold text-cyan-300">
                        {st.value}
                      </div>
                      <div className="depth-z-1 mt-1 text-xs font-semibold text-white">
                        {st.label}
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-400">{st.note}</div>
                    </div>
                  </TiltCard3D>
                </div>
              ))}
            </div>
          </div>
        </div>
      </Section3DReveal>
    </section>
  );
}
