"use client";

import React from "react";
import { ArrowUp, Github, Linkedin, Mail } from "lucide-react";
import { STUDIO_NAV, STUDIO_SERVICES, type StudioContactInfo } from "./data";

export function StudioFooter({ contact }: { contact: StudioContactInfo }) {
  const year = new Date().getFullYear();

  return (
    <footer className="relative border-t border-white/8 bg-[#05070A]">
      <div className="mx-auto w-full max-w-7xl px-4 py-14 sm:px-6 lg:px-8">
        <div className="grid gap-10 md:grid-cols-4">
          {/* Brand */}
          <div className="md:col-span-2">
            <a href="#home" className="flex items-center gap-3 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300">
              <span className="flex h-9 w-9 items-center justify-center rounded-lg border border-cyan-300/30 bg-gradient-to-br from-cyan-400/15 to-violet-500/15 font-display text-sm font-bold text-cyan-200">
                SS
              </span>
              <span className="font-display text-base font-bold text-white">Shourya Sinha</span>
            </a>
            <p className="mt-4 max-w-sm text-sm leading-relaxed text-slate-400">
              Full-Stack Developer &amp; Technology Solutions Engineer. Building digital
              experiences and engineering intelligent solutions for clients worldwide.
            </p>
            <div className="mt-5 flex gap-2">
              <a
                href={contact.githubUrl}
                target="_blank"
                rel="noreferrer"
                aria-label="GitHub profile"
                className="flex h-9 w-9 items-center justify-center rounded-full border border-white/12 bg-white/[0.04] text-slate-300 transition hover:border-cyan-300/40 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                <Github className="h-4 w-4" />
              </a>
              <a
                href={contact.linkedinUrl}
                target="_blank"
                rel="noreferrer"
                aria-label="LinkedIn profile"
                className="flex h-9 w-9 items-center justify-center rounded-full border border-white/12 bg-white/[0.04] text-slate-300 transition hover:border-cyan-300/40 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                <Linkedin className="h-4 w-4" />
              </a>
              <a
                href={`mailto:${contact.email}`}
                aria-label="Email Shourya Sinha"
                className="flex h-9 w-9 items-center justify-center rounded-full border border-white/12 bg-white/[0.04] text-slate-300 transition hover:border-cyan-300/40 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                <Mail className="h-4 w-4" />
              </a>
            </div>
          </div>

          {/* Navigate */}
          <nav aria-label="Footer">
            <h3 className="font-mono text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-500">
              Navigate
            </h3>
            <ul className="mt-4 flex flex-col gap-2.5">
              {STUDIO_NAV.map((item) => (
                <li key={item.href}>
                  <a
                    href={item.href}
                    className="text-sm text-slate-400 transition-colors hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 rounded"
                  >
                    {item.label}
                  </a>
                </li>
              ))}
            </ul>
          </nav>

          {/* Services */}
          <nav aria-label="Services">
            <h3 className="font-mono text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-500">
              Services
            </h3>
            <ul className="mt-4 flex flex-col gap-2.5">
              {STUDIO_SERVICES.slice(0, 6).map((s) => (
                <li key={s.id}>
                  <a
                    href="#services"
                    className="text-sm text-slate-400 transition-colors hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 rounded"
                  >
                    {s.title}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
        </div>

        <div className="mt-12 flex flex-col items-center justify-between gap-4 border-t border-white/8 pt-7 sm:flex-row">
          <p className="text-xs text-slate-500">
            © {year} Shourya Sinha. All rights reserved. Designed &amp; built with care.
          </p>
          <a
            href="#home"
            className="inline-flex items-center gap-2 rounded-full border border-white/12 bg-white/[0.04] px-4 py-2 text-xs font-semibold text-slate-200 transition hover:border-cyan-300/40 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
          >
            <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
            Back to top
          </a>
        </div>
      </div>
    </footer>
  );
}
