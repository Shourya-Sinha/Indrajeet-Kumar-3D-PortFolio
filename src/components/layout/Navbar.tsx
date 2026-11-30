"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, Download, Menu, X } from "lucide-react";
import type { NavigationItemDoc, SiteSettingsDoc } from "@/lib/db/types";

export function Navbar({
  settings,
  navigation,
  latestResumeVersion,
}: {
  settings: SiteSettingsDoc;
  navigation: NavigationItemDoc[];
  latestResumeVersion?: string;
}) {
  const [scrolled, setScrolled] = useState(false);
  const [scrollPct, setScrollPct] = useState(0);
  const [activeHash, setActiveHash] = useState("");
  const [mobileOpen, setMobileOpen] = useState(false);
  const headerItems = useMemo(
    () => navigation.filter((item) => item.zone === "header" && item.isVisible).slice(0, 5),
    [navigation]
  );

  useEffect(() => {
    const sectionIds = headerItems
      .map((item) => item.href.split("#")[1] || "")
      .filter(Boolean);
    const onScroll = () => {
      setScrolled(window.scrollY > 18);
      const maxScroll = Math.max(document.documentElement.scrollHeight - window.innerHeight, 1);
      setScrollPct(Math.min(100, Math.max(0, (window.scrollY / maxScroll) * 100)));
      let current = "";
      for (const id of sectionIds) {
        const section = document.getElementById(id);
        if (section && section.getBoundingClientRect().top <= 150) current = `#${id}`;
      }
      setActiveHash(current);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [headerItems]);

  const closeMenu = () => setMobileOpen(false);
  const renderNavItem = (item: NavigationItemDoc, mobile = false) => {
    const active = activeHash && item.href.endsWith(activeHash);
    const className = `h-nav-link${active ? " is-active" : ""}${mobile ? " is-mobile" : ""}`;
    return item.isExternal ? (
      <a key={item._id} href={item.href} target="_blank" rel="noopener noreferrer" className={className} onClick={mobile ? closeMenu : undefined}>
        {item.label}<ArrowUpRight aria-hidden="true" className="h-3.5 w-3.5" />
      </a>
    ) : (
      <Link key={item._id} href={item.href} className={className} onClick={mobile ? closeMenu : undefined}>
        {item.label}
      </Link>
    );
  };

  return (
    <header className={`h-site-header${scrolled ? " is-scrolled" : ""}`}>
      <div className="h-nav-shell">
        <Link href="/" className="h-brand" aria-label={`${settings.brandName} — home`}>
          <span className="h-brand-mark" aria-hidden="true">S<span>.</span></span>
          <span className="h-brand-copy">
            <strong>{settings.brandName}</strong>
            <small>{settings.alternateName}</small>
          </span>
        </Link>

        <nav className="h-desktop-nav" aria-label="Primary navigation">
          {headerItems.map((item) => renderNavItem(item))}
        </nav>

        <div className="h-nav-actions">
          <Link className="h-resume-link" href="/resume" aria-label={`Open resume ${latestResumeVersion || "v1.0"}`}>
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Resume</span>
          </Link>
          <Link className="h-contact-link" href="/#contact">
            Let&apos;s talk <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
          </Link>
          <button
            type="button"
            className="h-menu-toggle"
            onClick={() => setMobileOpen((open) => !open)}
            aria-expanded={mobileOpen}
            aria-label={mobileOpen ? "Close navigation menu" : "Open navigation menu"}
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>
      <div className="h-scroll-track" aria-hidden="true"><span style={{ width: `${scrollPct}%` }} /></div>
      {mobileOpen && (
        <nav className="h-mobile-nav" aria-label="Mobile navigation">
          {headerItems.map((item) => renderNavItem(item, true))}
          <Link className="h-nav-link is-mobile" href="/resume" onClick={closeMenu}>Resume archive</Link>
          <Link className="h-contact-link is-mobile-cta" href="/#contact" onClick={closeMenu}>
            Start a conversation <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </nav>
      )}
    </header>
  );
}
