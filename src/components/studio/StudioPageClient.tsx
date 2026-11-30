"use client";

import React, { useState } from "react";
import { StudioNavbar } from "./StudioNavbar";
import { InteractiveDotField } from "@/components/three/InteractiveDotField";
import { StudioHero } from "./StudioHero";
import { StudioProjects } from "./StudioProjects";
import { StudioServices } from "./StudioServices";
import { StudioAbout } from "./StudioAbout";
import { StudioCertificates } from "./StudioCertificates";
import { StudioContact } from "./StudioContact";
import { StudioFooter } from "./StudioFooter";
import { Hairline } from "./ui";
import type {
  StudioCertificateCard,
  StudioContactInfo,
  StudioProjectCard,
  TechGroup,
} from "./data";

export interface StudioPageData {
  projects: StudioProjectCard[];
  certificates: StudioCertificateCard[];
  techStack: TechGroup[];
  contact: StudioContactInfo;
}

export function StudioPageClient({ data }: { data: StudioPageData }) {
  const [selectedService, setSelectedService] = useState<string | undefined>();

  const handleSelectService = (title: string) => {
    setSelectedService(title);
    document.getElementById("contact")?.scrollIntoView({ behavior: "smooth" });
  };

  return (
    <div className="hyperiux-site relative min-h-screen bg-[#07090D] text-slate-100">
      <InteractiveDotField />
      <StudioNavbar />
      <main className="relative z-[2]">
        <StudioHero contact={data.contact} />
        <Hairline />
        <StudioProjects projects={data.projects} />
        <Hairline />
        <StudioServices onSelectService={handleSelectService} />
        <Hairline />
        <StudioAbout techStack={data.techStack} />
        <Hairline />
        <StudioCertificates certificates={data.certificates} />
        <Hairline />
        <StudioContact contact={data.contact} preselectedService={selectedService} />
      </main>
      <StudioFooter contact={data.contact} />
    </div>
  );
}
