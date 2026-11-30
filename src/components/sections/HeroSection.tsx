"use client";

import React, { useEffect, useRef } from "react";
import gsap from "gsap";
import { ArrowDown, ArrowRight, ArrowUpRight, Download } from "lucide-react";
import type { HeroContentDoc, SiteSettingsDoc } from "@/lib/db/types";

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
    if (!content || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const ctx = gsap.context(() => {
      gsap.fromTo(
        content.querySelectorAll("[data-hero-reveal]"),
        { y: 22, opacity: 0 },
        { y: 0, opacity: 1, stagger: 0.1, duration: 0.75, ease: "power3.out", clearProps: "transform" }
      );
    }, contentRef);
    return () => ctx.revert();
  }, []);

  const disciplines = [
    { id: "01", title: "Web platforms", detail: "Interfaces, applications & APIs", tags: "React · TypeScript · Node.js" },
    { id: "02", title: "Mobile products", detail: "Useful experiences across devices", tags: "React Native · Flutter" },
    { id: "03", title: "Secure engineering", detail: "Thoughtful architecture from day one", tags: "AppSec · Python · Cloud" },
  ];

  return (
    <section id="hero" className="h-hero-section">
      <div className="h-hero-grid" aria-hidden="true" />
      <div ref={contentRef} className="h-hero-layout">
        <div className="h-hero-copy">
          <div data-hero-reveal className="h-availability">
            <span className="h-status-dot" />
            {settings.availableForHire ? settings.availabilityStatus : hero.badgeText}
          </div>

          <p data-hero-reveal className="h-hero-kicker">
            {hero.primaryName}<span> / {hero.alternateName}</span>
          </p>
          <p data-hero-reveal className="h-hero-roles">{hero.roles.join("  ·  ")}</p>

          <h1 data-hero-reveal className="h-hero-title">
            {hero.headline}
          </h1>
          <p data-hero-reveal className="h-hero-description">{hero.subheading}</p>

          <div data-hero-reveal className="h-hero-ctas">
            <a className="h-button-primary" href="#projects">
              {hero.primaryCtaLabel}<ArrowRight className="h-4 w-4" aria-hidden="true" />
            </a>
            <a className="h-button-secondary" href="#contact">{hero.secondaryCtaLabel}<ArrowUpRight className="h-4 w-4" aria-hidden="true" /></a>
            <a className="h-resume-text" href={`/api/public/resume/download/${encodeURIComponent(latestVersion || "v1.0")}/pdf`} download>
              <Download className="h-4 w-4" aria-hidden="true" /> {hero.resumeCtaLabel}
            </a>
          </div>

          <a data-hero-reveal href="#about" className="h-scroll-cue">
            <span className="h-scroll-line" /><span>Scroll to explore</span><ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
          </a>
        </div>

        <div data-hero-reveal className="h-hero-visual" aria-label="Areas of focus">
          <div className="h-visual-topline">
            <span>INDEPENDENT TECHNOLOGY PARTNER</span><span>01 — 03</span>
          </div>
          <div className="h-visual-title-row">
            <span className="h-visual-orbit" aria-hidden="true"><i /><i /><i /></span>
            <div><span className="h-visual-label">A considered approach to</span><strong>Digital systems.</strong></div>
          </div>
          <div className="h-discipline-list">
            {disciplines.map((item) => (
              <a href="#expertise" className="h-discipline-row" key={item.id}>
                <span className="h-discipline-id">{item.id}</span>
                <span className="h-discipline-body"><strong>{item.title}</strong><small>{item.detail}</small></span>
                <span className="h-discipline-tags">{item.tags}</span>
                <ArrowUpRight className="h-discipline-arrow h-4 w-4" aria-hidden="true" />
              </a>
            ))}
          </div>
          <div className="h-visual-footer"><span>STRATEGY</span><i /><span>ENGINEERING</span><i /><span>CONTINUITY</span></div>
        </div>
      </div>
      <div className="h-hero-bottomline"><span>BASED IN {settings.location.toUpperCase()}</span><span>WORKING WITH PEOPLE EVERYWHERE <i>↗</i></span></div>
    </section>
  );
}
