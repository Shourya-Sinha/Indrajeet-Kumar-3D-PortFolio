import React from "react";

export function SectionHeader({
  eyebrow,
  title,
  subtitle,
  align = "left",
}: {
  eyebrow: string;
  title: string;
  subtitle?: string;
  align?: "left" | "center";
}) {
  return (
    <div data-3d-header className={`h-section-heading ${align === "center" ? "is-centered" : ""}`}>
      <p className="h-section-eyebrow"><span aria-hidden="true" />{eyebrow}</p>
      <h2>{title}</h2>
      {subtitle && <p className="h-section-subtitle">{subtitle}</p>}
    </div>
  );
}

export function StatusPill({ status }: { status: string }) {
  return <span className="h-status-pill"><span aria-hidden="true" />{status}</span>;
}
