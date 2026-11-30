"use client";

import React, { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowDown, MapPin } from "lucide-react";
import { PrimaryButton, SecondaryButton } from "./ui";
import type { StudioContactInfo } from "./data";

const LaptopScene = dynamic(
  () => import("./LaptopScene").then((m) => m.LaptopScene),
  { ssr: false }
);

const TECH_LINE = ["React", "Node.js", "Java", "React Native", "Flutter", "MongoDB"];

export function StudioHero({ contact }: { contact: StudioContactInfo }) {
  const reduce = useReducedMotion();
  const [compact, setCompact] = useState(false);
  const [sceneReady, setSceneReady] = useState(false);

  useEffect(() => {
    const mq = window.matchMedia("(max-width: 640px)");
    const update = () => setCompact(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    const t = window.setTimeout(() => setSceneReady(true), 250);
    return () => window.clearTimeout(t);
  }, []);

  const container = {
    hidden: {},
    show: { transition: { staggerChildren: reduce ? 0 : 0.09 } },
  };
  const item = {
    hidden: { opacity: 0, y: reduce ? 0 : 26 },
    show: { opacity: 1, y: 0, transition: { duration: 0.65, ease: [0.22, 1, 0.36, 1] as const } },
  };

  return (
    <section id="home" className="relative overflow-hidden pt-32 pb-16 sm:pt-36 lg:pt-40 lg:pb-24">
      {/* Ambient background */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-0">
        <div className="absolute -left-40 top-10 h-[28rem] w-[28rem] rounded-full bg-cyan-500/[0.07] blur-[120px]" />
        <div className="absolute -right-32 top-40 h-[26rem] w-[26rem] rounded-full bg-violet-600/[0.08] blur-[130px]" />
        <div className="absolute inset-0 bg-[linear-gradient(to_right,rgba(255,255,255,0.022)_1px,transparent_1px),linear-gradient(to_bottom,rgba(255,255,255,0.022)_1px,transparent_1px)] bg-[size:64px_64px] [mask-image:radial-gradient(ellipse_70%_60%_at_50%_35%,black,transparent)]" />
      </div>

      <div className="relative mx-auto grid w-full max-w-7xl items-center gap-12 px-4 sm:px-6 lg:grid-cols-2 lg:gap-8 lg:px-8">
        {/* Left — identity & CTAs */}
        <motion.div variants={container} initial="hidden" animate="show" className="max-w-xl">
          <motion.p variants={item}>
            <span className="inline-flex items-center gap-2 rounded-full border border-emerald-400/25 bg-emerald-400/[0.08] px-4 py-1.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-emerald-300">
              <span className="relative flex h-2 w-2">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-400" />
              </span>
              Available for Freelance Projects
            </span>
          </motion.p>

          <motion.p variants={item} className="mt-7 font-mono text-xs uppercase tracking-[0.24em] text-cyan-300/90">
            Shourya Sinha · Full-Stack Developer &amp; Technology Solutions Engineer
          </motion.p>

          <motion.h1
            variants={item}
            className="mt-4 font-display text-[2.6rem] font-extrabold leading-[1.04] tracking-tight text-white sm:text-6xl lg:text-[4.2rem]"
          >
            Building Digital Experiences.{" "}
            <span className="bg-gradient-to-r from-cyan-300 via-sky-400 to-violet-400 bg-clip-text text-transparent">
              Engineering Intelligent Solutions.
            </span>
          </motion.h1>

          <motion.p variants={item} className="mt-6 text-lg leading-relaxed text-slate-400">
            I help businesses build modern websites, scalable applications, intelligent digital
            products, and reliable technology solutions.
          </motion.p>

          <motion.div variants={item} className="mt-9 flex flex-wrap items-center gap-3">
            <PrimaryButton href="#projects">Explore My Projects</PrimaryButton>
            <SecondaryButton href="#services">Freelance Services</SecondaryButton>
          </motion.div>

          <motion.p variants={item} className="mt-5">
            <a
              href="#contact"
              className="group inline-flex items-center gap-1.5 text-sm font-medium text-slate-300 underline decoration-cyan-300/40 underline-offset-4 transition-colors hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 rounded"
            >
              Let&apos;s discuss your project
              <span aria-hidden="true" className="transition-transform duration-300 group-hover:translate-x-1">→</span>
            </a>
          </motion.p>

          <motion.div variants={item} className="mt-9 border-t border-white/8 pt-6">
            <p className="font-mono text-[11px] uppercase tracking-[0.2em] text-slate-500">
              Core technologies
            </p>
            <p className="mt-2.5 flex flex-wrap items-center gap-x-2 text-sm font-medium text-slate-300">
              {TECH_LINE.map((t, i) => (
                <React.Fragment key={t}>
                  {i > 0 && <span aria-hidden="true" className="text-cyan-400/50">·</span>}
                  <span>{t}</span>
                </React.Fragment>
              ))}
            </p>
            <p className="mt-4 inline-flex items-center gap-1.5 text-xs text-slate-500">
              <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
              {contact.location} · Working with clients worldwide
            </p>
          </motion.div>
        </motion.div>

        {/* Right — 3D workstation */}
        <motion.div
          initial={{ opacity: 0, scale: reduce ? 1 : 0.96 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: 0.8, delay: 0.15, ease: [0.22, 1, 0.36, 1] }}
          className="relative"
        >
          <div className="relative h-[340px] overflow-hidden rounded-3xl border border-white/10 bg-gradient-to-b from-[#0D1219] to-[#080B10] shadow-[0_30px_80px_rgba(0,0,0,0.55)] sm:h-[440px] lg:h-[520px]">
            {/* Studio backdrop glow */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_50%_38%,rgba(34,211,238,0.10),rgba(139,92,246,0.07)_45%,transparent_72%)]"
            />
            {sceneReady ? (
              <div className="absolute inset-0">
                <LaptopScene compact={compact} />
              </div>
            ) : (
              <div className="absolute inset-0 flex items-center justify-center">
                <div className="h-10 w-10 animate-spin rounded-full border-2 border-cyan-300/20 border-t-cyan-300" aria-hidden="true" />
                <span className="sr-only">Loading 3D workstation…</span>
              </div>
            )}
            {/* HUD labels */}
            <div className="pointer-events-none absolute inset-x-4 bottom-4 z-10 flex flex-wrap items-center justify-between gap-2">
              <span className="rounded-full border border-white/12 bg-black/55 px-3 py-1 text-[11px] font-medium text-slate-200 backdrop-blur-md">
                Developer Workstation · Live 3D
              </span>
              <span className="rounded-full border border-cyan-300/25 bg-cyan-400/10 px-3 py-1 font-mono text-[10px] font-semibold uppercase tracking-wider text-cyan-200 backdrop-blur-md">
                Move your cursor
              </span>
            </div>
          </div>

          {/* Floating stat chips (desktop) */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -left-4 top-8 hidden rounded-2xl border border-white/10 bg-[#0D1219]/85 px-4 py-3 shadow-xl backdrop-blur-md lg:block"
          >
            <p className="font-display text-lg font-bold text-cyan-300">5+ Years</p>
            <p className="text-[11px] text-slate-400">Engineering experience</p>
          </div>
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -right-3 bottom-16 hidden rounded-2xl border border-white/10 bg-[#0D1219]/85 px-4 py-3 shadow-xl backdrop-blur-md lg:block"
          >
            <p className="font-display text-lg font-bold text-violet-300">Full-Stack</p>
            <p className="text-[11px] text-slate-400">Web · Mobile · AI · APIs</p>
          </div>
        </motion.div>
      </div>

      {/* Scroll cue */}
      <div className="relative mx-auto mt-14 flex w-full max-w-7xl justify-center px-4">
        <a
          href="#projects"
          aria-label="Scroll to projects"
          className="group flex flex-col items-center gap-2 text-slate-500 transition-colors hover:text-cyan-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 rounded-full px-3 py-1"
        >
          <span className="font-mono text-[10px] uppercase tracking-[0.24em]">Scroll</span>
          <ArrowDown className="h-4 w-4 animate-bounce" aria-hidden="true" />
        </a>
      </div>
    </section>
  );
}
