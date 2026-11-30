"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Award, ExternalLink, X } from "lucide-react";
import { Reveal, SectionHeading } from "./ui";
import type { StudioCertificateCard } from "./data";

function CertificateVisual({ cert }: { cert: StudioCertificateCard }) {
  if (cert.previewImageUrl) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={cert.previewImageUrl}
        alt={`Certificate preview: ${cert.title}`}
        loading="lazy"
        className="h-44 w-full object-cover transition-transform duration-500 group-hover:scale-[1.03]"
      />
    );
  }
  return (
    <div
      aria-hidden="true"
      className="flex h-44 w-full items-center justify-center bg-gradient-to-br from-[#0D1420] via-[#0B0F16] to-[#120E1E]"
    >
      <div className="flex flex-col items-center gap-2 text-center">
        <Award className="h-10 w-10 text-cyan-300/70" />
        <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-slate-500">
          Certificate preview
        </span>
      </div>
    </div>
  );
}

export function StudioCertificates({
  certificates,
}: {
  certificates: StudioCertificateCard[];
}) {
  const [selected, setSelected] = useState<StudioCertificateCard | null>(null);

  const close = useCallback(() => setSelected(null), []);

  useEffect(() => {
    if (!selected) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
    };
  }, [selected, close]);

  return (
    <section id="certificates" className="relative scroll-mt-24 py-20 sm:py-24">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="Credentials"
          title="Certificates & Achievements"
          description="Verified certifications and professional achievements. Select any certificate to view it in full."
        />

        <div className="mt-14 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {certificates.map((cert, i) => (
            <Reveal key={`${cert.title}-${i}`} delay={i * 0.06}>
              <article className="group flex h-full flex-col overflow-hidden rounded-3xl border border-white/10 bg-[#0D1219]/80 backdrop-blur-md transition-all duration-300 hover:-translate-y-1 hover:border-cyan-300/30">
                <button
                  type="button"
                  onClick={() => setSelected(cert)}
                  className="block text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-cyan-300"
                  aria-label={`View certificate: ${cert.title}`}
                >
                  <CertificateVisual cert={cert} />
                </button>
                <div className="flex flex-1 flex-col gap-2 p-6">
                  <h3 className="font-display text-base font-bold leading-snug text-white">
                    {cert.title}
                  </h3>
                  <p className="text-sm text-slate-400">{cert.issuer}</p>
                  <dl className="mt-1 flex flex-col gap-1 text-xs text-slate-500">
                    <div className="flex gap-2">
                      <dt className="font-mono uppercase tracking-wider">Issued</dt>
                      <dd>{cert.issueDate}</dd>
                    </div>
                    {cert.credentialId && (
                      <div className="flex gap-2">
                        <dt className="font-mono uppercase tracking-wider">Credential</dt>
                        <dd className="truncate">{cert.credentialId}</dd>
                      </div>
                    )}
                  </dl>
                  {cert.isPlaceholder && (
                    <span className="mt-1 self-start rounded-full border border-amber-300/25 bg-amber-400/10 px-3 py-1 text-[11px] font-semibold uppercase tracking-wider text-amber-200">
                      Placeholder
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => setSelected(cert)}
                    className="mt-auto inline-flex items-center gap-1.5 self-start pt-3 text-sm font-semibold text-cyan-300 transition-colors hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 rounded"
                  >
                    <ExternalLink className="h-4 w-4" aria-hidden="true" />
                    View certificate
                  </button>
                </div>
              </article>
            </Reveal>
          ))}
        </div>
      </div>

      {/* Lightbox */}
      {selected && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Certificate details: ${selected.title}`}
          className="fixed inset-0 z-[80] flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
          onClick={close}
        >
          <div
            className="relative max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-3xl border border-white/12 bg-[#0D1219] shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              onClick={close}
              aria-label="Close certificate viewer"
              className="absolute right-4 top-4 z-10 flex h-9 w-9 items-center justify-center rounded-full border border-white/15 bg-black/60 text-slate-100 backdrop-blur-md transition hover:border-cyan-300/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
            >
              <X className="h-5 w-5" />
            </button>
            <CertificateVisual cert={selected} />
            <div className="p-6 sm:p-8">
              <h3 className="font-display text-xl font-bold text-white">{selected.title}</h3>
              <p className="mt-1 text-slate-400">{selected.issuer}</p>
              {selected.description && (
                <p className="mt-4 leading-relaxed text-slate-300">{selected.description}</p>
              )}
              <dl className="mt-5 grid gap-3 rounded-2xl border border-white/10 bg-white/[0.03] p-4 text-sm sm:grid-cols-2">
                <div>
                  <dt className="font-mono text-[11px] uppercase tracking-wider text-slate-500">Issue date</dt>
                  <dd className="mt-1 text-slate-200">{selected.issueDate}</dd>
                </div>
                <div>
                  <dt className="font-mono text-[11px] uppercase tracking-wider text-slate-500">Credential ID</dt>
                  <dd className="mt-1 break-all text-slate-200">{selected.credentialId || "—"}</dd>
                </div>
              </dl>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
