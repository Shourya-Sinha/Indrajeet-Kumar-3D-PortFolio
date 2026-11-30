import type {
  CertificationDoc,
  ProjectDoc,
  SiteSettingsDoc,
  SkillDoc,
} from "@/lib/db/types";

/**
 * Studio (v2) static catalog data.
 *
 * The 8 freelance services below are the canonical service catalog for the
 * Studio experience (Master Prompt §6). They describe real offerings and do
 * not invent clients, testimonials, revenue, or success statistics.
 */

export interface StudioService {
  id: string;
  title: string;
  tagline: string;
  items: string[];
}

export const STUDIO_SERVICES: StudioService[] = [
  {
    id: "web-development",
    title: "Web Development",
    tagline: "Modern, fast, and scalable websites and web applications.",
    items: [
      "Business websites",
      "Portfolio websites",
      "E-commerce websites",
      "Web applications",
      "Custom dashboards",
      "Responsive frontend development",
      "Backend development",
    ],
  },
  {
    id: "mobile-development",
    title: "Mobile Application Development",
    tagline: "Cross-platform mobile apps with native performance.",
    items: [
      "Android applications",
      "iOS applications",
      "Cross-platform development",
      "React Native",
      "Flutter",
      "Mobile app APIs",
      "App maintenance",
    ],
  },
  {
    id: "seo-optimization",
    title: "SEO & Website Optimization",
    tagline: "Technical SEO and performance engineering that ranks.",
    items: [
      "Technical SEO",
      "On-page SEO",
      "Website speed optimization",
      "Core Web Vitals improvements",
      "Search engine indexing",
      "Website performance audits",
    ],
  },
  {
    id: "cms-ai",
    title: "CMS & AI-Enabled CMS",
    tagline: "Content platforms with intelligent, AI-assisted workflows.",
    items: [
      "Custom CMS development",
      "Admin dashboards",
      "Content management systems",
      "AI-powered content workflows",
      "AI-assisted website management",
      "Role-based content administration",
    ],
  },
  {
    id: "ai-api",
    title: "AI & API Integration",
    tagline: "Intelligence and third-party integrations, done properly.",
    items: [
      "AI API integration",
      "Chatbot integration",
      "AI-powered business tools",
      "Third-party API integration",
      "Payment gateway integration",
      "Automation workflows",
    ],
  },
  {
    id: "chat-support",
    title: "Chat Applications & Customer Support Systems",
    tagline: "Real-time communication and support infrastructure.",
    items: [
      "Real-time chat applications",
      "Customer ticketing systems",
      "Support dashboards",
      "Customer communication platforms",
      "Socket.IO applications",
      "Notification systems",
    ],
  },
  {
    id: "it-support",
    title: "Software & IT Support",
    tagline: "Reliable remote support for systems and software.",
    items: [
      "Remote software support",
      "Windows troubleshooting",
      "Windows installation and configuration",
      "Software installation and maintenance",
      "System optimization",
      "Technical consulting",
    ],
  },
  {
    id: "networking",
    title: "Networking & Infrastructure",
    tagline: "Connectivity, routing, and infrastructure assistance.",
    items: [
      "WAN configuration",
      "Router configuration",
      "Network troubleshooting",
      "Internet connectivity support",
      "Basic network setup",
      "Remote infrastructure assistance",
    ],
  },
];

export interface TechGroup {
  label: string;
  technologies: string[];
}

export const STUDIO_TECH_STACK: TechGroup[] = [
  {
    label: "Frontend",
    technologies: ["React", "TypeScript", "JavaScript", "HTML", "CSS", "Tailwind CSS"],
  },
  {
    label: "Backend",
    technologies: ["Node.js", "Express", "Java", "Spring Boot"],
  },
  {
    label: "Mobile",
    technologies: ["React Native", "Expo", "Flutter"],
  },
  {
    label: "Database",
    technologies: ["MongoDB", "MySQL", "PostgreSQL"],
  },
  {
    label: "Tools & APIs",
    technologies: ["Git", "GitHub", "Docker", "REST APIs"],
  },
];

export const STUDIO_NAV = [
  { label: "Home", href: "#home" },
  { label: "Projects", href: "#projects" },
  { label: "Freelance Services", href: "#services" },
  { label: "About", href: "#about" },
  { label: "Certificates", href: "#certificates" },
  { label: "Contact", href: "#contact" },
] as const;

export const STUDIO_BUDGETS = [
  "Under ₹25,000",
  "₹25,000 – ₹50,000",
  "₹50,000 – ₹1,00,000",
  "₹1,00,000 – ₹2,50,000",
  "₹2,50,000+",
  "To be discussed",
] as const;

/* ------------------------------------------------------------------ */
/* Fallback content — used only when the database has no records yet.  */
/* Clearly labelled as concept/placeholder content.                     */
/* ------------------------------------------------------------------ */

export interface StudioProjectCard {
  slug: string;
  title: string;
  summary: string;
  category: string;
  technologies: string[];
  githubUrl: string;
  liveUrl?: string;
  imageUrl?: string;
  imageAlt: string;
  featured: boolean;
  isPlaceholder?: boolean;
}

export function mapProjectDoc(p: ProjectDoc): StudioProjectCard {
  return {
    slug: p.slug,
    title: p.title,
    summary: p.summary,
    category: p.category,
    technologies: p.technologies ?? [],
    githubUrl: p.githubUrl || "https://github.com/Shourya-Sinha",
    liveUrl: p.liveUrl || undefined,
    imageUrl: p.imageUrl || undefined,
    imageAlt: p.imageAlt || p.title,
    featured: (p.featuredRank ?? 99) <= 2,
  };
}

export const FALLBACK_PROJECTS: StudioProjectCard[] = [
  {
    slug: "concept-saas-dashboard",
    title: "Concept — SaaS Analytics Dashboard",
    summary:
      "A concept project demonstrating a multi-tenant analytics dashboard with role-based access, realtime charts, and a clean design system.",
    category: "SaaS Platforms",
    technologies: ["React", "TypeScript", "Node.js", "MongoDB"],
    githubUrl: "https://github.com/Shourya-Sinha",
    imageAlt: "Concept SaaS analytics dashboard preview",
    featured: true,
    isPlaceholder: true,
  },
  {
    slug: "concept-mobile-app",
    title: "Concept — Cross-Platform Mobile App",
    summary:
      "A concept mobile application built with React Native, featuring offline-first data sync, push notifications, and secure authentication.",
    category: "Mobile Applications",
    technologies: ["React Native", "Expo", "REST APIs"],
    githubUrl: "https://github.com/Shourya-Sinha",
    imageAlt: "Concept mobile application preview",
    featured: true,
    isPlaceholder: true,
  },
  {
    slug: "concept-ai-support",
    title: "Concept — AI Support Assistant",
    summary:
      "A concept AI-powered customer support tool with chatbot integration, ticket triage, and an admin review dashboard.",
    category: "AI Applications",
    technologies: ["React", "Node.js", "Socket.IO", "AI APIs"],
    githubUrl: "https://github.com/Shourya-Sinha",
    imageAlt: "Concept AI support assistant preview",
    featured: false,
    isPlaceholder: true,
  },
  {
    slug: "concept-backend-system",
    title: "Concept — Scalable Backend System",
    summary:
      "A concept backend service with JWT authentication, rate limiting, caching, and a documented REST API designed for scale.",
    category: "Backend Systems",
    technologies: ["Node.js", "Express", "PostgreSQL", "Docker"],
    githubUrl: "https://github.com/Shourya-Sinha",
    imageAlt: "Concept backend system preview",
    featured: false,
    isPlaceholder: true,
  },
];

export interface StudioCertificateCard {
  id: string;
  title: string;
  issuer: string;
  issueDate: string;
  credentialId?: string;
  previewImageUrl?: string;
  description: string;
  isPlaceholder?: boolean;
}

export function mapCertificationDoc(c: CertificationDoc): StudioCertificateCard {
  return {
    id: c._id,
    title: c.title,
    issuer: c.issuer,
    issueDate: c.issueDate || "—",
    credentialId: c.credentialId || undefined,
    previewImageUrl: c.previewImageUrl || undefined,
    description: c.description || "",
  };
}

export const FALLBACK_CERTIFICATES: StudioCertificateCard[] = [
  {
    id: "placeholder-cert-1",
    title: "Certificate — Add via Admin CMS",
    issuer: "Issuing organization",
    issueDate: "—",
    description:
      "Placeholder slot. Real certificates can be added from the Admin CMS (Certifications) and will appear here automatically.",
    isPlaceholder: true,
  },
  {
    id: "placeholder-cert-2",
    title: "Certificate — Add via Admin CMS",
    issuer: "Issuing organization",
    issueDate: "—",
    description:
      "Placeholder slot. Upload a certificate preview image in the Admin CMS to replace this placeholder.",
    isPlaceholder: true,
  },
  {
    id: "placeholder-cert-3",
    title: "Certificate — Add via Admin CMS",
    issuer: "Issuing organization",
    issueDate: "—",
    description:
      "Placeholder slot. Credential ID and verification link can be attached per certificate in the Admin CMS.",
    isPlaceholder: true,
  },
];

/** Group DB skills into the Studio tech-stack display. */
export function mapSkillsToTechStack(skills: SkillDoc[]): TechGroup[] {
  if (!skills.length) return STUDIO_TECH_STACK;
  const byCategory = new Map<string, string[]>();
  for (const s of skills) {
    const list = byCategory.get(s.category) ?? [];
    list.push(s.name);
    byCategory.set(s.category, list);
  }
  const order = [
    "Frontend Engineering",
    "Backend Engineering",
    "Mobile Development",
    "Database",
    "DevOps and Infrastructure",
    "Languages",
  ];
  const groups: TechGroup[] = [];
  for (const cat of order) {
    const techs = byCategory.get(cat);
    if (techs?.length) groups.push({ label: cat.replace(" Engineering", ""), technologies: techs });
  }
  return groups.length ? groups : STUDIO_TECH_STACK;
}

export interface StudioContactInfo {
  email: string;
  githubUrl: string;
  linkedinUrl: string;
  location: string;
}

export function mapContactInfo(settings: SiteSettingsDoc | null): StudioContactInfo {
  return {
    email: settings?.contactEmail || "Krindrajeet.c@gmail.com",
    githubUrl: settings?.githubUrl || "https://github.com/Shourya-Sinha",
    linkedinUrl: settings?.linkedinUrl || "https://linkedin.com/in/indrajeetsinha1",
    location: settings?.location || "Patna, Bihar, India",
  };
}
