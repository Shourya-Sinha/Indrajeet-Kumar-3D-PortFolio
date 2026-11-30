import type { Metadata } from "next";
import { StudioPageClient, type StudioPageData } from "@/components/studio/StudioPageClient";
import {
  FALLBACK_CERTIFICATES,
  FALLBACK_PROJECTS,
  mapCertificationDoc,
  mapContactInfo,
  mapProjectDoc,
  mapSkillsToTechStack,
} from "@/components/studio/data";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Shourya Sinha — Full-Stack Developer & Technology Solutions Engineer",
  description:
    "Building Digital Experiences. Engineering Intelligent Solutions. Premium 3D developer portfolio and freelance technology services by Shourya Sinha — web, mobile, AI, APIs, SEO, and IT support.",
  keywords: [
    "Shourya Sinha",
    "Full-Stack Developer",
    "Freelance Web Development",
    "React Native Developer",
    "Technology Solutions Engineer",
  ],
  openGraph: {
    title: "Shourya Sinha — Building Digital Experiences. Engineering Intelligent Solutions.",
    description:
      "Premium 3D developer portfolio and freelance technology services: web development, mobile apps, AI & API integration, SEO, CMS, chat systems, IT support, and networking.",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "Shourya Sinha — Full-Stack Developer & Technology Solutions Engineer",
    description:
      "Building Digital Experiences. Engineering Intelligent Solutions.",
  },
};

async function loadStudioData(): Promise<StudioPageData> {
  try {
    const { getPublicPortfolioData } = await import("@/lib/portfolio/public-data");
    const data = await getPublicPortfolioData();

    const projects = data.projects?.length
      ? data.projects.map(mapProjectDoc)
      : FALLBACK_PROJECTS;

    const certificates = data.certifications?.length
      ? data.certifications.map(mapCertificationDoc)
      : FALLBACK_CERTIFICATES;

    return {
      projects,
      certificates,
      techStack: mapSkillsToTechStack(data.skills ?? []),
      contact: mapContactInfo(data.siteSettings ?? null),
    };
  } catch {
    // Database unavailable (e.g. static build without a store) — serve
    // clearly-labelled fallback content so the page always renders.
    return {
      projects: FALLBACK_PROJECTS,
      certificates: FALLBACK_CERTIFICATES,
      techStack: mapSkillsToTechStack([]),
      contact: mapContactInfo(null),
    };
  }
}

export default async function StudioPage() {
  const data = await loadStudioData();
  return <StudioPageClient data={data} />;
}
