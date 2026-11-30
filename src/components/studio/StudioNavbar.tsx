"use client";

import React, { useEffect, useState } from "react";
import { ArrowUpRight, Menu, X } from "lucide-react";
import { STUDIO_NAV } from "./data";

export function StudioNavbar() {
  const [scrolled, setScrolled] = useState(false);
  const [active, setActive] = useState("#home");
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    const ids = STUDIO_NAV.map((n) => n.href.slice(1));
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) setActive(`#${entry.target.id}`);
        }
      },
      { rootMargin: "-40% 0px -55% 0px" }
    );
    ids.forEach((id) => {
      const el = document.getElementById(id);
      if (el) observer.observe(el);
    });
    return () => observer.disconnect();
  }, []);

  return (
    <header className="fixed inset-x-0 top-0 z-50">
      <div
        className={`mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 transition-all duration-300 sm:px-6 lg:px-8 ${
          scrolled ? "py-3" : "py-5"
        }`}
      >
        {/* Glass backdrop */}
        <div
          aria-hidden="true"
          className={`pointer-events-none absolute inset-0 border-b transition-all duration-300 ${
            scrolled
              ? "border-white/8 bg-[#07090D]/85 backdrop-blur-xl"
              : "border-transparent bg-transparent"
          }`}
        />

        {/* Brand */}
        <a
          href="#home"
          className="relative z-10 flex items-center gap-3 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
          aria-label="Shourya Sinha — back to top"
        >
          <span className="flex h-9 w-9 items-center justify-center rounded-lg border border-cyan-300/30 bg-gradient-to-br from-cyan-400/15 to-violet-500/15 font-display text-sm font-bold text-cyan-200">
            SS
          </span>
          <span className="leading-tight">
            <span className="block font-display text-sm font-bold tracking-wide text-white">
              Shourya Sinha
            </span>
            <span className="block font-mono text-[10px] uppercase tracking-[0.18em] text-slate-400">
              Technology Partner
            </span>
          </span>
        </a>

        {/* Desktop nav */}
        <nav aria-label="Primary" className="relative z-10 hidden items-center gap-1 lg:flex">
          {STUDIO_NAV.map((item) => {
            const isActive = active === item.href;
            return (
              <a
                key={item.href}
                href={item.href}
                aria-current={isActive ? "true" : undefined}
                className={`relative rounded-full px-4 py-2 text-sm font-medium transition-colors duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 ${
                  isActive ? "text-white" : "text-slate-400 hover:text-slate-100"
                }`}
              >
                {item.label}
                <span
                  aria-hidden="true"
                  className={`absolute inset-x-4 -bottom-0.5 h-px bg-gradient-to-r from-cyan-300 to-violet-400 transition-opacity duration-300 ${
                    isActive ? "opacity-100" : "opacity-0"
                  }`}
                />
              </a>
            );
          })}
        </nav>

        <div className="relative z-10 flex items-center gap-2">
          <a
            href="#contact"
            className="hidden items-center gap-1.5 rounded-full bg-gradient-to-r from-cyan-400 to-sky-500 px-5 py-2.5 text-sm font-semibold text-slate-950 shadow-[0_6px_24px_rgba(34,211,238,0.25)] transition-all duration-300 hover:brightness-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 focus-visible:ring-offset-2 focus-visible:ring-offset-[#07090D] sm:inline-flex"
          >
            Let&apos;s Work Together
            <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
          </a>
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            aria-label={open ? "Close menu" : "Open menu"}
            className="inline-flex h-10 w-10 items-center justify-center rounded-full border border-white/12 bg-white/[0.04] text-slate-100 backdrop-blur-md transition hover:border-cyan-300/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 lg:hidden"
          >
            {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>

      {/* Mobile menu */}
      {open && (
        <nav
          aria-label="Mobile"
          className="mx-4 rounded-2xl border border-white/10 bg-[#0B0F16]/95 p-3 shadow-2xl backdrop-blur-xl lg:hidden"
        >
          {STUDIO_NAV.map((item) => (
            <a
              key={item.href}
              href={item.href}
              onClick={() => setOpen(false)}
              className={`block rounded-xl px-4 py-3 text-base font-medium transition-colors ${
                active === item.href
                  ? "bg-white/[0.06] text-white"
                  : "text-slate-300 hover:bg-white/[0.04] hover:text-white"
              }`}
            >
              {item.label}
            </a>
          ))}
          <a
            href="#contact"
            onClick={() => setOpen(false)}
            className="mt-2 flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-cyan-400 to-sky-500 px-4 py-3 text-base font-semibold text-slate-950"
          >
            Let&apos;s Work Together
            <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
          </a>
        </nav>
      )}
    </header>
  );
}
