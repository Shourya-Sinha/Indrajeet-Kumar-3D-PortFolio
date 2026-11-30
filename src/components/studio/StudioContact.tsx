"use client";

import React, { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Github, Linkedin, Loader2, Mail, MapPin, Send } from "lucide-react";
import { Reveal, SectionHeading } from "./ui";
import { STUDIO_BUDGETS, STUDIO_SERVICES, type StudioContactInfo } from "./data";

type Status = "idle" | "submitting" | "success" | "error";

const inputCls =
  "w-full rounded-xl border border-white/12 bg-white/[0.04] px-4 py-3 text-sm text-slate-100 placeholder:text-slate-500 transition-colors focus:border-cyan-300/50 focus:outline-none focus:ring-2 focus:ring-cyan-300/30";

export function StudioContact({
  contact,
  preselectedService,
}: {
  contact: StudioContactInfo;
  preselectedService?: string;
}) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [projectType, setProjectType] = useState("");
  const [budget, setBudget] = useState("");
  const [description, setDescription] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [status, setStatus] = useState<Status>("idle");
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (preselectedService) setProjectType(preselectedService);
  }, [preselectedService]);

  function validate() {
    const next: Record<string, string> = {};
    if (name.trim().length < 2) next.name = "Please enter your name.";
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim()))
      next.email = "Please enter a valid email address.";
    if (!projectType) next.projectType = "Please select a project type.";
    if (description.trim().length < 10)
      next.description = "Please describe your project (minimum 10 characters).";
    setErrors(next);
    return Object.keys(next).length === 0;
  }

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!validate()) return;
    setStatus("submitting");
    setMessage("");
    try {
      const res = await fetch("/api/public/contact", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          fullName: name.trim(),
          email: email.trim(),
          serviceCategory: projectType,
          budget,
          preferredContactMethod: "Email",
          description: description.trim(),
        }),
      });
      const data = await res.json().catch(() => null);
      if (res.ok && data?.ok) {
        setStatus("success");
        setMessage(
          data.message ||
            "Thank you — your inquiry has been received. I will get back to you shortly."
        );
        setName("");
        setEmail("");
        setProjectType("");
        setBudget("");
        setDescription("");
      } else {
        setStatus("error");
        setMessage(
          data?.error ||
            "We could not send your inquiry right now. Please email directly using the link beside the form."
        );
      }
    } catch {
      setStatus("error");
      setMessage(
        "Network error while sending. Please email directly using the link beside the form."
      );
    }
  }

  const mailto = `mailto:${contact.email}?subject=${encodeURIComponent(
    `Project inquiry${projectType ? ` — ${projectType}` : ""}`
  )}&body=${encodeURIComponent(description || "Hi Shourya, I would like to discuss a project.")}`;

  return (
    <section id="contact" className="relative scroll-mt-24 py-20 sm:py-24">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute bottom-0 left-1/2 h-72 w-[42rem] -translate-x-1/2 rounded-full bg-cyan-500/[0.05] blur-[120px]"
      />
      <div className="relative mx-auto w-full max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="Contact"
          title="Have a project in mind?"
          description="Let's discuss how technology can help your business grow."
        />

        <div className="mt-14 grid gap-8 lg:grid-cols-5">
          {/* Contact info */}
          <Reveal className="lg:col-span-2">
            <div className="flex h-full flex-col gap-4">
              <a
                href={`mailto:${contact.email}`}
                className="group flex items-center gap-4 rounded-2xl border border-white/10 bg-[#0D1219]/80 p-5 backdrop-blur-md transition hover:border-cyan-300/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-cyan-300/25 bg-cyan-400/10 text-cyan-300">
                  <Mail className="h-5 w-5" aria-hidden="true" />
                </span>
                <span>
                  <span className="block text-xs font-medium uppercase tracking-wider text-slate-500">Email</span>
                  <span className="block break-all text-sm font-semibold text-slate-100 group-hover:text-cyan-200">
                    {contact.email}
                  </span>
                </span>
              </a>
              <a
                href={contact.githubUrl}
                target="_blank"
                rel="noreferrer"
                className="group flex items-center gap-4 rounded-2xl border border-white/10 bg-[#0D1219]/80 p-5 backdrop-blur-md transition hover:border-cyan-300/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-white/15 bg-white/[0.05] text-slate-200">
                  <Github className="h-5 w-5" aria-hidden="true" />
                </span>
                <span>
                  <span className="block text-xs font-medium uppercase tracking-wider text-slate-500">GitHub</span>
                  <span className="block text-sm font-semibold text-slate-100 group-hover:text-cyan-200">
                    github.com/Shourya-Sinha
                  </span>
                </span>
              </a>
              <a
                href={contact.linkedinUrl}
                target="_blank"
                rel="noreferrer"
                className="group flex items-center gap-4 rounded-2xl border border-white/10 bg-[#0D1219]/80 p-5 backdrop-blur-md transition hover:border-cyan-300/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-white/15 bg-white/[0.05] text-slate-200">
                  <Linkedin className="h-5 w-5" aria-hidden="true" />
                </span>
                <span>
                  <span className="block text-xs font-medium uppercase tracking-wider text-slate-500">LinkedIn</span>
                  <span className="block text-sm font-semibold text-slate-100 group-hover:text-cyan-200">
                    Connect professionally
                  </span>
                </span>
              </a>
              <div className="flex items-center gap-4 rounded-2xl border border-white/10 bg-[#0D1219]/80 p-5 backdrop-blur-md">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-white/15 bg-white/[0.05] text-slate-200">
                  <MapPin className="h-5 w-5" aria-hidden="true" />
                </span>
                <span>
                  <span className="block text-xs font-medium uppercase tracking-wider text-slate-500">Location</span>
                  <span className="block text-sm font-semibold text-slate-100">{contact.location}</span>
                </span>
              </div>
              <p className="px-1 text-xs leading-relaxed text-slate-500">
                Prefer email?{" "}
                <a href={mailto} className="font-medium text-cyan-300 underline-offset-4 hover:underline">
                  Open your mail app
                </a>{" "}
                — your message will be pre-filled with the details above.
              </p>
            </div>
          </Reveal>

          {/* Form */}
          <Reveal delay={0.1} className="lg:col-span-3">
            <form
              onSubmit={onSubmit}
              noValidate
              className="rounded-3xl border border-white/10 bg-[#0D1219]/80 p-6 backdrop-blur-md sm:p-8"
            >
              <div className="grid gap-5 sm:grid-cols-2">
                <div>
                  <label htmlFor="studio-name" className="mb-1.5 block text-sm font-medium text-slate-200">
                    Name *
                  </label>
                  <input
                    id="studio-name"
                    type="text"
                    autoComplete="name"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Your full name"
                    aria-invalid={!!errors.name}
                    aria-describedby={errors.name ? "studio-name-error" : undefined}
                    className={inputCls}
                  />
                  {errors.name && (
                    <p id="studio-name-error" className="mt-1.5 text-xs text-rose-300">{errors.name}</p>
                  )}
                </div>
                <div>
                  <label htmlFor="studio-email" className="mb-1.5 block text-sm font-medium text-slate-200">
                    Email *
                  </label>
                  <input
                    id="studio-email"
                    type="email"
                    autoComplete="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@company.com"
                    aria-invalid={!!errors.email}
                    aria-describedby={errors.email ? "studio-email-error" : undefined}
                    className={inputCls}
                  />
                  {errors.email && (
                    <p id="studio-email-error" className="mt-1.5 text-xs text-rose-300">{errors.email}</p>
                  )}
                </div>
                <div>
                  <label htmlFor="studio-type" className="mb-1.5 block text-sm font-medium text-slate-200">
                    Project type *
                  </label>
                  <select
                    id="studio-type"
                    value={projectType}
                    onChange={(e) => setProjectType(e.target.value)}
                    aria-invalid={!!errors.projectType}
                    aria-describedby={errors.projectType ? "studio-type-error" : undefined}
                    className={`${inputCls} appearance-none [&>option]:bg-[#0D1219]`}
                  >
                    <option value="">Select a service…</option>
                    {STUDIO_SERVICES.map((s) => (
                      <option key={s.id} value={s.title}>
                        {s.title}
                      </option>
                    ))}
                    <option value="Other / Not sure yet">Other / Not sure yet</option>
                  </select>
                  {errors.projectType && (
                    <p id="studio-type-error" className="mt-1.5 text-xs text-rose-300">{errors.projectType}</p>
                  )}
                </div>
                <div>
                  <label htmlFor="studio-budget" className="mb-1.5 block text-sm font-medium text-slate-200">
                    Budget range
                  </label>
                  <select
                    id="studio-budget"
                    value={budget}
                    onChange={(e) => setBudget(e.target.value)}
                    className={`${inputCls} appearance-none [&>option]:bg-[#0D1219]`}
                  >
                    <option value="">Select a range (optional)…</option>
                    {STUDIO_BUDGETS.map((b) => (
                      <option key={b} value={b}>
                        {b}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="sm:col-span-2">
                  <label htmlFor="studio-desc" className="mb-1.5 block text-sm font-medium text-slate-200">
                    Project description *
                  </label>
                  <textarea
                    id="studio-desc"
                    rows={5}
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="Tell me about your project — goals, timeline, and anything else that matters…"
                    aria-invalid={!!errors.description}
                    aria-describedby={errors.description ? "studio-desc-error" : undefined}
                    className={`${inputCls} resize-y`}
                  />
                  {errors.description && (
                    <p id="studio-desc-error" className="mt-1.5 text-xs text-rose-300">{errors.description}</p>
                  )}
                </div>
              </div>

              {status === "success" && (
                <div role="status" className="mt-5 flex items-start gap-3 rounded-xl border border-emerald-400/30 bg-emerald-400/10 px-4 py-3 text-sm text-emerald-200">
                  <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
                  {message}
                </div>
              )}
              {status === "error" && (
                <div role="alert" className="mt-5 flex items-start gap-3 rounded-xl border border-rose-400/30 bg-rose-400/10 px-4 py-3 text-sm text-rose-200">
                  <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
                  {message}
                </div>
              )}

              <button
                type="submit"
                disabled={status === "submitting"}
                className="mt-6 inline-flex w-full items-center justify-center gap-2 rounded-full bg-gradient-to-r from-cyan-400 to-sky-500 px-7 py-3.5 text-sm font-semibold text-slate-950 shadow-[0_8px_30px_rgba(34,211,238,0.25)] transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 focus-visible:ring-offset-2 focus-visible:ring-offset-[#07090D] sm:w-auto"
              >
                {status === "submitting" ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    Sending…
                  </>
                ) : (
                  <>
                    <Send className="h-4 w-4" aria-hidden="true" />
                    Send Inquiry
                  </>
                )}
              </button>
              <p className="mt-3 text-xs text-slate-500">
                Your inquiry is saved securely and emailed to me directly. No spam, ever.
              </p>
            </form>
          </Reveal>
        </div>
      </div>
    </section>
  );
}
