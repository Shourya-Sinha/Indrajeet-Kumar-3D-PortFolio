# Studio — Premium 3D Portfolio (v2)

A second, premium portfolio experience added alongside the existing site,
built to the Master Prompt specification. It lives at **`/studio`** inside
this same Next.js codebase, so the existing CMS, admin panel, resume engine,
and APIs are fully preserved and reused.

## What was built

- **Hero** — Two-column layout: availability badge, "Building Digital
  Experiences. Engineering Intelligent Solutions." headline, dual CTAs,
  "Let's discuss your project" link, and the compact tech line
  (React · Node.js · Java · React Native · Flutter · MongoDB).
- **3D workstation** (`LaptopScene.tsx`) — A premium laptop built from
  optimized Three.js primitives with a canvas-textured code-editor screen
  (sidebar, tabs, syntax-highlighted code, status bar), floating dashboard
  and terminal panels, soft studio lighting, sparse particles, contact
  shadows, gentle mouse parallax, and slow drift. Lazy-loaded, DPR-capped,
  reduced-motion aware, simplified on mobile. No external models/HDRs.
- **Projects** — Featured + supporting layout using your real CMS project
  data (screenshot, category, tech, Live Demo + GitHub buttons). Clearly
  labelled concept placeholders appear only if the database is empty.
- **Freelance Services** — All 8 services from the brief (Web, Mobile, SEO,
  CMS & AI-CMS, AI & API, Chat/Support, IT Support, Networking) with
  deliverable checklists and a "Discuss Your Requirements" CTA that
  pre-fills the contact form.
- **About + Tech Stack** — Philosophy, approach, strengths, and the
  Frontend / Backend / Mobile / Database / Tools groups.
- **Certificates** — Gallery with lightbox modal (title, issuer, date,
  credential ID). Real CMS data; labelled placeholders otherwise.
- **Contact** — Validated form (name, email, project type, budget,
  description) posting to the existing `/api/public/contact` endpoint with
  honest success/error states and a mailto fallback.
- **Plus** — Glass sticky navbar with active-section indicator and mobile
  menu, short preloader (~0.85s max), scroll reveals, subtle desktop cursor
  glow, hairline separators, footer with back-to-top, SEO/OG metadata,
  semantic HTML, keyboard focus states, and reduced-motion support.

## Files

```
src/app/studio/page.tsx                 Route + SEO metadata + data loading
src/components/studio/
  StudioPageClient.tsx                  Page assembly, preloader, cursor glow
  StudioNavbar.tsx                      Sticky glass navigation
  StudioHero.tsx                        Two-column hero
  LaptopScene.tsx                       3D laptop workstation (R3F)
  StudioProjects.tsx                    Project showcase
  StudioServices.tsx                    8-service catalog
  StudioAbout.tsx                       About + technology stack
  StudioCertificates.tsx                Certificate gallery + lightbox
  StudioContact.tsx                     Validated inquiry form
  StudioFooter.tsx                      Footer
  ui.tsx                                Reveal, headings, buttons
  data.ts                               Service catalog, fallbacks, mappers
```

## Run it

```bash
npm install
npm run dev        # then open http://localhost:3000/studio
```

The original site remains untouched at `/`. Content (projects,
certificates, skills, contact details) is managed from the existing
`/admin` CMS — Studio picks it up automatically.

## Design notes (authentic upgrades)

- Restrained "studio" palette (deep charcoal, graphite, cyan/violet used
  sparingly) instead of neon-cyber styling, per the brief's anti-gaming
  direction.
- No stock imagery: project/certificate visuals fall back to generated
  gradient panels; the 3D scene uses zero external assets.
- No invented clients, testimonials, revenue, or statistics anywhere.
