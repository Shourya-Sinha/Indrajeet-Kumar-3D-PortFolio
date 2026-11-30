"use client";

import React from "react";
import {
  ArrowRight,
  Bot,
  Check,
  Globe,
  MessagesSquare,
  Network,
  Search,
  Smartphone,
  SquarePen,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import { Reveal, SectionHeading } from "./ui";
import { STUDIO_SERVICES, type StudioService } from "./data";

const SERVICE_ICONS: Record<string, LucideIcon> = {
  "web-development": Globe,
  "mobile-development": Smartphone,
  "seo-optimization": Search,
  "cms-ai": SquarePen,
  "ai-api": Bot,
  "chat-support": MessagesSquare,
  "it-support": Wrench,
  networking: Network,
};

function ServiceCard({
  service,
  index,
  onSelect,
}: {
  service: StudioService;
  index: number;
  onSelect: (title: string) => void;
}) {
  const Icon = SERVICE_ICONS[service.id] ?? Globe;
  return (
    <Reveal delay={(index % 4) * 0.06}>
      <article className="group flex h-full flex-col rounded-3xl border border-white/10 bg-[#0D1219]/80 p-6 backdrop-blur-md transition-all duration-300 hover:-translate-y-1 hover:border-cyan-300/30 hover:shadow-[0_20px_50px_rgba(34,211,238,0.08)] sm:p-7">
        <div className="flex items-start justify-between">
          <span className="flex h-12 w-12 items-center justify-center rounded-2xl border border-cyan-300/25 bg-gradient-to-br from-cyan-400/15 to-violet-500/15 text-cyan-300 transition-transform duration-300 group-hover:scale-105">
            <Icon className="h-6 w-6" aria-hidden="true" />
          </span>
          <span aria-hidden="true" className="font-mono text-xs text-slate-600">
            {String(index + 1).padStart(2, "0")}
          </span>
        </div>
        <h3 className="mt-5 font-display text-lg font-bold leading-snug text-white">
          {service.title}
        </h3>
        <p className="mt-2 text-sm leading-relaxed text-slate-400">{service.tagline}</p>
        <ul className="mt-4 flex flex-col gap-2">
          {service.items.map((item) => (
            <li key={item} className="flex items-start gap-2 text-sm text-slate-300">
              <Check className="mt-0.5 h-4 w-4 shrink-0 text-cyan-300" aria-hidden="true" />
              {item}
            </li>
          ))}
        </ul>
        <button
          type="button"
          onClick={() => onSelect(service.title)}
          className="mt-6 inline-flex items-center gap-1.5 self-start rounded-full px-2 py-1 text-sm font-semibold text-cyan-300 transition-colors hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
        >
          Discuss this service
          <ArrowRight className="h-4 w-4 transition-transform duration-300 group-hover:translate-x-1" aria-hidden="true" />
        </button>
      </article>
    </Reveal>
  );
}

export function StudioServices({
  onSelectService,
}: {
  onSelectService: (title: string) => void;
}) {
  return (
    <section id="services" className="relative scroll-mt-24 py-20 sm:py-24">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute left-1/2 top-0 h-72 w-[42rem] -translate-x-1/2 rounded-full bg-violet-600/[0.05] blur-[120px]"
      />
      <div className="relative mx-auto w-full max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="Freelance Services"
          title="Technology Services, End to End"
          description="A complete catalog of freelance technology services — from your first website to intelligent, scalable platforms."
        />

        <div className="mt-14 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
          {STUDIO_SERVICES.map((s, i) => (
            <ServiceCard key={s.id} service={s} index={i} onSelect={onSelectService} />
          ))}
        </div>

        <Reveal className="mt-12 flex flex-col items-center gap-3 text-center">
          <p className="text-slate-400">Not sure which service fits your project?</p>
          <a
            href="#contact"
            className="inline-flex items-center gap-2 rounded-full bg-gradient-to-r from-cyan-400 to-sky-500 px-7 py-3.5 text-sm font-semibold text-slate-950 shadow-[0_8px_30px_rgba(34,211,238,0.25)] transition hover:brightness-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 focus-visible:ring-offset-2 focus-visible:ring-offset-[#07090D]"
          >
            Discuss Your Requirements
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </a>
        </Reveal>
      </div>
    </section>
  );
}
