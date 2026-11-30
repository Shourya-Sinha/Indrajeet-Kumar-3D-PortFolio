"use client";

import React from "react";
import { ArrowUpRight, ExternalLink, Github, Layers } from "lucide-react";
import { Reveal, SectionHeading } from "./ui";
import type { StudioProjectCard } from "./data";

function ProjectVisual({ project, large }: { project: StudioProjectCard; large: boolean }) {
  if (project.imageUrl) {
    return (
      <div className={`relative overflow-hidden ${large ? "h-64 sm:h-80" : "h-48"}`}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={project.imageUrl}
          alt={project.imageAlt}
          loading="lazy"
          className="h-full w-full object-cover transition-transform duration-700 group-hover:scale-[1.04]"
        />
        <div aria-hidden="true" className="absolute inset-0 bg-gradient-to-t from-[#0B0F16] via-transparent to-transparent" />
      </div>
    );
  }
  // Elegant generated placeholder visual (no stock imagery)
  return (
    <div
      aria-hidden="true"
      className={`relative flex items-center justify-center overflow-hidden bg-gradient-to-br from-[#0D1420] via-[#0B0F16] to-[#120E1E] ${large ? "h-64 sm:h-80" : "h-48"}`}
    >
      <div className="absolute inset-0 bg-[linear-gradient(to_right,rgba(255,255,255,0.03)_1px,transparent_1px),linear-gradient(to_bottom,rgba(255,255,255,0.03)_1px,transparent_1px)] bg-[size:36px_36px]" />
      <div className="absolute h-40 w-40 rounded-full bg-cyan-400/10 blur-3xl transition-opacity duration-500 group-hover:opacity-100" />
      <Layers className="relative h-12 w-12 text-cyan-300/70 transition-transform duration-500 group-hover:scale-110" />
    </div>
  );
}

function ProjectCard({ project, large, index }: { project: StudioProjectCard; large: boolean; index: number }) {
  return (
    <Reveal delay={index * 0.06} className={large ? "lg:col-span-2" : ""}>
      <article className="group flex h-full flex-col overflow-hidden rounded-3xl border border-white/10 bg-[#0D1219]/80 shadow-[0_18px_50px_rgba(0,0,0,0.4)] backdrop-blur-md transition-all duration-300 hover:-translate-y-1 hover:border-cyan-300/30 hover:shadow-[0_24px_60px_rgba(34,211,238,0.10)]">
        <ProjectVisual project={project} large={large} />
        <div className="flex flex-1 flex-col gap-3 p-6 sm:p-7">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full border border-violet-300/25 bg-violet-400/10 px-3 py-1 text-[11px] font-semibold uppercase tracking-wider text-violet-200">
              {project.category}
            </span>
            {project.isPlaceholder && (
              <span className="rounded-full border border-amber-300/25 bg-amber-400/10 px-3 py-1 text-[11px] font-semibold uppercase tracking-wider text-amber-200">
                Concept project
              </span>
            )}
          </div>
          <h3 className="font-display text-xl font-bold leading-snug text-white sm:text-2xl">
            {project.title}
          </h3>
          <p className="text-sm leading-relaxed text-slate-400">{project.summary}</p>
          <ul aria-label="Technologies used" className="mt-auto flex flex-wrap gap-1.5 pt-2">
            {project.technologies.slice(0, 6).map((t) => (
              <li
                key={t}
                className="rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-1 font-mono text-[11px] text-slate-300"
              >
                {t}
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap gap-2.5 pt-3">
            {project.liveUrl && (
              <a
                href={project.liveUrl}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 rounded-full bg-gradient-to-r from-cyan-400 to-sky-500 px-4 py-2 text-xs font-semibold text-slate-950 transition hover:brightness-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                Live Demo
              </a>
            )}
            <a
              href={project.githubUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/[0.04] px-4 py-2 text-xs font-semibold text-slate-100 transition hover:border-cyan-300/40 hover:bg-white/[0.08] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
            >
              <Github className="h-3.5 w-3.5" aria-hidden="true" />
              GitHub
            </a>
            {!project.isPlaceholder && (
              <a
                href={`/projects/${project.slug}`}
                className="inline-flex items-center gap-1.5 rounded-full px-3 py-2 text-xs font-semibold text-cyan-300 transition hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                Case study
                <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
              </a>
            )}
          </div>
        </div>
      </article>
    </Reveal>
  );
}

export function StudioProjects({ projects }: { projects: StudioProjectCard[] }) {
  const featured = projects.filter((p) => p.featured);
  const rest = projects.filter((p) => !p.featured);
  const ordered = [...featured, ...rest];

  return (
    <section id="projects" className="relative scroll-mt-24 py-20 sm:py-24">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="Portfolio"
          title="Selected Projects"
          description="Real solutions built with thoughtful engineering and modern technology."
        />

        <div className="mt-14 grid gap-6 md:grid-cols-2 lg:grid-cols-3">
          {ordered.map((p, i) => (
            <ProjectCard key={p.slug} project={p} large={i < 2} index={i} />
          ))}
        </div>

        <Reveal className="mt-10 text-center">
          <a
            href="https://github.com/Shourya-Sinha"
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-2 rounded-full border border-white/12 bg-white/[0.04] px-6 py-3 text-sm font-semibold text-slate-100 transition hover:border-cyan-300/40 hover:bg-white/[0.08] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
          >
            <Github className="h-4 w-4" aria-hidden="true" />
            View more on GitHub
            <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
          </a>
        </Reveal>
      </div>
    </section>
  );
}
