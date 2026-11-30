"use client";

import React, { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowUpRight, LockKeyhole, Search, X } from "lucide-react";
import type { SkillDoc } from "@/lib/db/types";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { TiltCard3D } from "@/components/ui/TiltCard3D";
import { Section3DReveal } from "@/components/ui/Section3DReveal";

const highlightedLanguageDetails: Record<string, string> = {
  Python: "1+ yr",
  "Unix Shell Script": "1+ yr",
  C: "2+ yrs · Basic",
  TypeScript: "2+ yrs",
};

export function ExpertiseSection({ skills }: { skills: SkillDoc[] }) {
  const categories = useMemo(() => {
    const seen: string[] = [];
    for (const skill of skills) {
      if (!seen.includes(skill.category)) seen.push(skill.category);
    }
    return seen;
  }, [skills]);

  const [activeCategory, setActiveCategory] = useState<string>(categories[0] || "Languages");
  const [vaultCategory, setVaultCategory] = useState<string>(categories[0] || "Languages");
  const [vaultOpen, setVaultOpen] = useState(false);
  const [query, setQuery] = useState("");

  const filteredSkills = useMemo(
    () => skills.filter((skill) => skill.category === activeCategory),
    [skills, activeCategory]
  );

  const vaultSkills = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return skills.filter((skill) => {
      const matchesCategory = skill.category === vaultCategory;
      const matchesQuery = !normalizedQuery ||
        skill.name.toLowerCase().includes(normalizedQuery) ||
        skill.category.toLowerCase().includes(normalizedQuery);
      return matchesCategory && matchesQuery;
    });
  }, [skills, vaultCategory, query]);

  useEffect(() => {
    if (!vaultOpen) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setVaultOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [vaultOpen]);

  const experienceFor = (skill: SkillDoc) =>
    highlightedLanguageDetails[skill.name] || skill.experienceYears;

  return (
    <section id="expertise" className="relative py-24 sm:py-32">
      <Section3DReveal className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeader
          eyebrow="Technical Expertise"
          title="Full-Spectrum Engineering & Security Stack"
          subtitle="Explore the languages, platforms, and security disciplines behind my work. One shared interaction canvas runs across the page; enter the stack vault to browse the full catalog."
        />

        <div className="mt-12 grid items-stretch gap-8 lg:grid-cols-12">
          {/* Interactive 2D signal field — intentionally replaces the old 3D orbital graphic. */}
          <div data-3d-card className="lg:col-span-5">
            <TiltCard3D maxTilt={5} depth={14} className="h-full">
              <div className="glass-panel glass-panel-hover preserve-3d relative min-h-[400px] h-full overflow-hidden rounded-3xl border border-cyan-300/15">
                <div aria-hidden="true" className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_25%_28%,rgba(34,211,238,0.12),transparent_38%),radial-gradient(ellipse_at_78%_64%,rgba(139,92,246,0.11),transparent_42%),linear-gradient(145deg,rgba(8,17,29,0.92),rgba(8,9,19,0.98))]" />
                <div aria-hidden="true" className="pointer-events-none absolute inset-0 opacity-[0.18] [background-image:linear-gradient(rgba(148,163,184,0.22)_1px,transparent_1px),linear-gradient(90deg,rgba(148,163,184,0.22)_1px,transparent_1px)] [background-size:32px_32px] [mask-image:radial-gradient(ellipse_at_center,black,transparent_80%)]" />
                <div aria-hidden="true" className="pointer-events-none absolute inset-0 bg-gradient-to-b from-transparent via-transparent to-[#050608]/90" />
                <div className="pointer-events-none absolute inset-x-0 top-0 flex items-center justify-between gap-3 p-5">
                  <span className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-[#080d16]/65 px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.18em] text-cyan-200 backdrop-blur-md">
                    <span className="h-1.5 w-1.5 rounded-full bg-cyan-300 shadow-[0_0_10px_rgba(103,232,249,0.85)]" />
                    Shared page field
                  </span>
                  <span className="rounded-full border border-white/10 bg-black/30 px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.14em] text-slate-400 backdrop-blur-md">
                    One canvas · full page
                  </span>
                </div>

                <div className="absolute inset-x-0 bottom-0 p-6 sm:p-7">
                  <p className="font-mono text-[10px] uppercase tracking-[0.22em] text-cyan-300/80">
                    Engineering domains
                  </p>
                  <h3 className="mt-2 font-display text-2xl font-bold tracking-tight text-white sm:text-3xl">
                    A stack built to connect.
                  </h3>
                  <p className="mt-2 max-w-sm text-sm leading-relaxed text-slate-300/80">
                    Move across the field to send a soft ripple through the signal lines.
                  </p>
                  <button
                    type="button"
                    onClick={() => {
                      setVaultCategory(activeCategory);
                      setQuery("");
                      setVaultOpen(true);
                    }}
                    className="group mt-5 inline-flex items-center gap-2 rounded-full border border-cyan-200/30 bg-cyan-300/[0.1] px-4 py-2.5 text-sm font-semibold text-cyan-100 shadow-[0_8px_28px_rgba(34,211,238,0.1)] transition-all duration-300 hover:-translate-y-0.5 hover:border-cyan-200/60 hover:bg-cyan-300/[0.17] hover:shadow-[0_12px_34px_rgba(34,211,238,0.2)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-200"
                  >
                    <LockKeyhole className="h-4 w-4" aria-hidden="true" />
                    Enter the stack vault
                    <ArrowUpRight className="h-4 w-4 transition-transform duration-300 group-hover:-translate-y-0.5 group-hover:translate-x-0.5" aria-hidden="true" />
                  </button>
                </div>
              </div>
            </TiltCard3D>
          </div>

          {/* Domain tabs and skill cards */}
          <div className="space-y-6 lg:col-span-7">
            <div data-3d-card className="flex flex-wrap gap-2">
              {categories.map((category) => {
                const active = category === activeCategory;
                return (
                  <button
                    key={category}
                    type="button"
                    onClick={() => setActiveCategory(category)}
                    aria-pressed={active}
                    className={`rounded-full border px-4 py-2 text-xs font-semibold transition duration-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 ${
                      active
                        ? "-translate-y-0.5 border-cyan-400/65 bg-cyan-400/15 text-cyan-100 shadow-[0_4px_0_rgba(0,229,255,0.18),0_0_24px_rgba(0,229,255,0.14)]"
                        : "border-white/10 bg-white/[0.03] text-slate-300 hover:-translate-y-0.5 hover:border-cyan-400/35 hover:text-white"
                    }`}
                  >
                    {category}
                  </button>
                );
              })}
            </div>

            <div key={activeCategory} className="grid gap-3.5 sm:grid-cols-2">
              {filteredSkills.map((skill, index) => {
                const experience = experienceFor(skill);
                const isBasic = experience.toLowerCase().includes("basic");
                return (
                  <motion.div
                    key={skill._id}
                    data-3d-card
                    initial={{ opacity: 0, y: 14 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.35, delay: index * 0.035 }}
                  >
                    <TiltCard3D maxTilt={8} depth={14}>
                      <div className="glass-panel glass-panel-hover preserve-3d group rounded-2xl border border-white/[0.07] p-4 transition-colors hover:border-cyan-300/20">
                        <div className="depth-z-2 flex min-h-7 items-start justify-between gap-3">
                          <span className="font-display text-base font-bold text-white">{skill.name}</span>
                          <span className={`shrink-0 rounded-full border px-2.5 py-1 font-mono text-[10px] leading-none ${
                            isBasic
                              ? "border-amber-300/20 bg-amber-300/[0.07] text-amber-100/85"
                              : "border-cyan-300/15 bg-cyan-300/[0.06] text-cyan-100/85"
                          }`}>
                            {experience}
                          </span>
                        </div>
                        <div className="mt-3 flex items-center justify-between gap-2 text-[11px] text-slate-400">
                          <span>{skill.category}</span>
                          <span className="h-px flex-1 bg-gradient-to-r from-white/10 to-transparent" />
                          <span className="font-mono text-slate-500">{String(skill.order).padStart(2, "0")}</span>
                        </div>
                      </div>
                    </TiltCard3D>
                  </motion.div>
                );
              })}
            </div>

            <button
              type="button"
              onClick={() => {
                setVaultCategory(activeCategory);
                setQuery("");
                setVaultOpen(true);
              }}
              className="inline-flex items-center gap-2 text-sm font-medium text-slate-400 transition-colors hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
            >
              Browse the complete stack
              <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      </Section3DReveal>

      {/* Full-screen interactive stack vault */}
      <AnimatePresence>
        {vaultOpen && typeof document !== "undefined" && createPortal(
          <motion.div
            className="fixed inset-0 z-[100] flex items-center justify-center overflow-y-auto bg-[#030509]/90 p-3 backdrop-blur-xl sm:p-6"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.28 }}
            onMouseDown={(event) => {
              if (event.target === event.currentTarget) setVaultOpen(false);
            }}
            role="presentation"
          >
            <motion.div
              role="dialog"
              aria-modal="true"
              aria-labelledby="stack-vault-title"
              className="relative my-auto w-full max-w-6xl overflow-hidden rounded-[28px] border border-white/10 bg-[#090d15] shadow-[0_32px_120px_rgba(0,0,0,0.65)]"
              initial={{ opacity: 0, y: 28, scale: 0.97, clipPath: "inset(8% 4% 8% 4% round 28px)" }}
              animate={{ opacity: 1, y: 0, scale: 1, clipPath: "inset(0% 0% 0% 0% round 28px)" }}
              exit={{ opacity: 0, y: 16, scale: 0.985 }}
              transition={{ type: "spring", damping: 26, stiffness: 210 }}
            >
              <div aria-hidden="true" className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_12%_0%,rgba(34,211,238,0.13),transparent_36%),radial-gradient(ellipse_at_90%_100%,rgba(139,92,246,0.12),transparent_38%)]" />
              <div className="relative flex max-h-[min(92vh,900px)] flex-col">
                <header className="flex items-start justify-between gap-4 border-b border-white/[0.08] px-5 py-5 sm:px-8 sm:py-7">
                  <div>
                    <p className="font-mono text-[10px] uppercase tracking-[0.24em] text-cyan-300">Interactive stack explorer</p>
                    <h2 id="stack-vault-title" className="mt-2 font-display text-2xl font-bold text-white sm:text-3xl">Full-Spectrum Stack Vault</h2>
                    <p className="mt-1 text-sm text-slate-400">Browse by domain or search across the active category.</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setVaultOpen(false)}
                    aria-label="Close stack vault"
                    className="rounded-full border border-white/10 bg-white/[0.04] p-2.5 text-slate-300 transition hover:border-white/25 hover:bg-white/[0.09] hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
                  >
                    <X className="h-5 w-5" aria-hidden="true" />
                  </button>
                </header>

                <div className="relative grid min-h-0 flex-1 lg:grid-cols-[260px_1fr]">
                  <nav aria-label="Stack domains" className="flex gap-2 overflow-x-auto border-b border-white/[0.08] p-4 lg:block lg:space-y-1 lg:overflow-y-auto lg:border-b-0 lg:border-r lg:p-5">
                    {categories.map((category) => {
                      const active = vaultCategory === category;
                      const count = skills.filter((skill) => skill.category === category).length;
                      return (
                        <button
                          key={category}
                          type="button"
                          onClick={() => setVaultCategory(category)}
                          aria-pressed={active}
                          className={`flex shrink-0 items-center justify-between gap-5 rounded-xl border px-3.5 py-2.5 text-left text-xs font-medium transition lg:w-full ${
                            active
                              ? "border-cyan-300/20 bg-cyan-300/[0.08] text-cyan-100"
                              : "border-transparent text-slate-400 hover:border-white/10 hover:bg-white/[0.035] hover:text-white"
                          }`}
                        >
                          <span>{category}</span>
                          <span className="font-mono text-[10px] text-slate-500">{String(count).padStart(2, "0")}</span>
                        </button>
                      );
                    })}
                  </nav>

                  <div className="min-h-0 overflow-y-auto p-4 sm:p-6 lg:p-7">
                    <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-slate-500">Selected domain</p>
                        <h3 className="mt-1 font-display text-xl font-semibold text-white">{vaultCategory}</h3>
                      </div>
                      <label className="flex min-w-[200px] items-center gap-2 rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-slate-400 focus-within:border-cyan-300/40">
                        <Search className="h-4 w-4 shrink-0" aria-hidden="true" />
                        <span className="sr-only">Search skills in this domain</span>
                        <input
                          type="search"
                          value={query}
                          onChange={(event) => setQuery(event.target.value)}
                          placeholder="Filter this domain…"
                          className="w-full bg-transparent text-sm text-white outline-none placeholder:text-slate-600"
                        />
                      </label>
                    </div>

                    {vaultSkills.length > 0 ? (
                      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                        {vaultSkills.map((skill, index) => {
                          const experience = experienceFor(skill);
                          const basic = experience.toLowerCase().includes("basic");
                          return (
                            <motion.article
                              key={skill._id}
                              layout
                              initial={{ opacity: 0, y: 10 }}
                              animate={{ opacity: 1, y: 0 }}
                              transition={{ duration: 0.25, delay: index * 0.025 }}
                              className="group rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 transition duration-300 hover:-translate-y-1 hover:border-cyan-300/25 hover:bg-cyan-300/[0.045]"
                            >
                              <div className="flex items-start justify-between gap-3">
                                <h4 className="font-display font-semibold text-white">{skill.name}</h4>
                                <span className={`shrink-0 rounded-full border px-2 py-1 font-mono text-[9px] ${basic ? "border-amber-300/20 text-amber-100/80" : "border-cyan-300/15 text-cyan-100/80"}`}>
                                  {experience}
                                </span>
                              </div>
                              <p className="mt-3 text-xs leading-relaxed text-slate-500">{skill.description || "Applied in project and product engineering."}</p>
                              <div className="mt-4 h-px bg-gradient-to-r from-cyan-300/25 via-white/[0.06] to-transparent" />
                              <p className="mt-3 font-mono text-[9px] uppercase tracking-[0.16em] text-slate-600">Domain {String(skill.order).padStart(2, "0")}</p>
                            </motion.article>
                          );
                        })}
                      </div>
                    ) : (
                      <div className="rounded-2xl border border-dashed border-white/10 p-10 text-center text-sm text-slate-500">No skills in this category match that search.</div>
                    )}
                  </div>
                </div>
              </div>
            </motion.div>
          </motion.div>,
          document.body
        )}
      </AnimatePresence>
    </section>
  );
}
