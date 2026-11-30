"use client";

import React from "react";
import { Compass, ShieldCheck, Sparkles, Target } from "lucide-react";
import { Reveal, SectionHeading } from "./ui";
import type { TechGroup } from "./data";

const PRINCIPLES = [
  {
    icon: Target,
    title: "Practical by default",
    text: "I build solutions that solve real business problems — not technology for its own sake. Every feature earns its place.",
  },
  {
    icon: Compass,
    title: "Thoughtful engineering",
    text: "Clean architecture, maintainable code, and systems designed to scale with your business rather than against it.",
  },
  {
    icon: ShieldCheck,
    title: "Reliability first",
    text: "Secure authentication, careful data handling, and production-grade practices on every project — large or small.",
  },
  {
    icon: Sparkles,
    title: "Modern experiences",
    text: "Interfaces that feel premium and perform fast, combining modern frontend craft with dependable backend engineering.",
  },
];

const STRENGTHS = [
  "Full-stack web development (React, TypeScript, Node.js)",
  "Mobile applications (React Native, Expo, Flutter)",
  "Backend systems, APIs & database architecture",
  "AI integration and automation workflows",
  "Technical support, networking & IT consulting",
];

export function StudioAbout({ techStack }: { techStack: TechGroup[] }) {
  return (
    <section id="about" className="relative scroll-mt-24 py-20 sm:py-24">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="About"
          title="A Technology Partner You Can Rely On"
          align="left"
        />

        <div className="mt-12 grid gap-10 lg:grid-cols-5">
          {/* Intro + philosophy */}
          <div className="lg:col-span-3">
            <Reveal>
              <p className="text-lg leading-relaxed text-slate-300">
                I build practical, reliable, and thoughtfully designed digital solutions. My work
                combines software engineering, modern frontend experiences, backend architecture,
                and real-world technical problem solving.
              </p>
              <p className="mt-4 leading-relaxed text-slate-400">
                As an independent technology partner, I help businesses and individuals turn ideas
                into working software — websites, applications, intelligent tools, and the
                infrastructure behind them. Whether it is a complete product build or focused
                technical assistance, the goal is the same: dependable technology that moves your
                work forward.
              </p>
            </Reveal>

            <div className="mt-8 grid gap-4 sm:grid-cols-2">
              {PRINCIPLES.map((p, i) => (
                <Reveal key={p.title} delay={i * 0.06}>
                  <div className="h-full rounded-2xl border border-white/10 bg-[#0D1219]/70 p-5 backdrop-blur-md transition-colors duration-300 hover:border-cyan-300/25">
                    <p.icon className="h-5 w-5 text-cyan-300" aria-hidden="true" />
                    <h3 className="mt-3 font-display text-base font-bold text-white">{p.title}</h3>
                    <p className="mt-1.5 text-sm leading-relaxed text-slate-400">{p.text}</p>
                  </div>
                </Reveal>
              ))}
            </div>
          </div>

          {/* Strengths + approach */}
          <div className="lg:col-span-2">
            <Reveal delay={0.1}>
              <div className="rounded-3xl border border-white/10 bg-gradient-to-b from-[#0D1219] to-[#0A0D12] p-6 sm:p-7">
                <h3 className="font-display text-lg font-bold text-white">Technical strengths</h3>
                <ul className="mt-4 flex flex-col gap-3">
                  {STRENGTHS.map((s) => (
                    <li key={s} className="flex items-start gap-2.5 text-sm text-slate-300">
                      <span aria-hidden="true" className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-cyan-300" />
                      {s}
                    </li>
                  ))}
                </ul>
                <div className="mt-6 border-t border-white/8 pt-5">
                  <h4 className="font-mono text-[11px] uppercase tracking-[0.2em] text-slate-500">
                    My approach
                  </h4>
                  <ol className="mt-3 flex flex-col gap-2.5 text-sm text-slate-400">
                    {[
                      "Understand the problem and constraints first",
                      "Design a clear, maintainable architecture",
                      "Build in small, verifiable increments",
                      "Test, document, and hand over cleanly",
                    ].map((step, i) => (
                      <li key={step} className="flex items-start gap-3">
                        <span className="font-mono text-xs font-semibold text-cyan-300">
                          {String(i + 1).padStart(2, "0")}
                        </span>
                        {step}
                      </li>
                    ))}
                  </ol>
                </div>
              </div>
            </Reveal>
          </div>
        </div>

        {/* Technology stack */}
        <div className="mt-16">
          <Reveal>
            <h3 className="font-display text-2xl font-bold text-white">Technology Stack</h3>
            <p className="mt-2 max-w-xl text-slate-400">
              A focused, production-proven toolkit — chosen for reliability and long-term
              maintainability.
            </p>
          </Reveal>
          <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {techStack.map((group, i) => (
              <Reveal key={group.label} delay={i * 0.05}>
                <div className="h-full rounded-2xl border border-white/10 bg-[#0D1219]/70 p-5 backdrop-blur-md">
                  <h4 className="font-mono text-[11px] font-semibold uppercase tracking-[0.18em] text-cyan-300">
                    {group.label}
                  </h4>
                  <ul className="mt-3.5 flex flex-wrap gap-1.5">
                    {group.technologies.map((t) => (
                      <li
                        key={t}
                        className="rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-1 text-xs font-medium text-slate-200"
                      >
                        {t}
                      </li>
                    ))}
                  </ul>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
