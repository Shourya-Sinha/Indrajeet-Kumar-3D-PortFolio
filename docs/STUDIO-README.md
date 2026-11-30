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
- **Interactive particle portrait** (`ParticlePortrait.tsx`) — Your real
  photographic portrait is sampled into thousands of colored Three.js points.
  The custom GPU shader adds subtle depth, cursor repulsion, scatter/reform,
  scroll-driven reveal, and smooth transitions between Portrait, Structure,
  Ripples, and Network modes. Mobile sampling is reduced, reduced motion is
  respected, and a photograph fallback appears if WebGL is unavailable. The
  processed transparent portrait lives at `public/images/indrajeet-particle-portrait.png`;
  replace that file later to use another portrait without changing code. Its
  path is centralized in `src/config/visualConfig.ts`. The original upload is
  retained at `public/images/indrajeet-source.jpg`. The previous `LaptopScene.tsx`
  remains in the repository but is no longer used as the primary hero visual.
- **About portrait reveal** — The About section uses the same particle renderer
  to assemble your portrait as the section scrolls into view, alongside your
  biography, MCA/Cybersecurity education, and specialties.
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
  StudioHero.tsx                        Two-column hero + ScrollTrigger
  LaptopScene.tsx                       Retained legacy workstation visual
  StudioProjects.tsx                    Project showcase
src/components/ParticlePortrait.tsx     GPU-shader portrait + mode controls
src/hooks/useParticlePortrait.ts        Photo sampling + particle geometry
src/components/sections/AboutSection.tsx Scroll-triggered portrait + biography
src/components/layout/PublicShell.tsx  Shared public page shell
src/components/ui/GlobalInteractionCanvas.tsx  Shared ambient canvas
src/config/visualConfig.ts              Central image path + visual settings
public/images/indrajeet-particle-portrait.png  Processed transparent portrait
public/images/indrajeet-source.jpg      Original uploaded portrait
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

The main portfolio remains at `/`. Its About section reuses the same
photographic particle renderer, revealing your portrait as the section enters
view; the public shell supplies one shared ambient canvas behind the page.
Content (projects, certificates, skills, contact details) is managed from the
existing `/admin` CMS — Studio picks it up automatically.

## Design notes (authentic upgrades)

- Restrained "studio" palette (deep charcoal, graphite, cyan/violet used
  sparingly) instead of neon-cyber styling, per the brief's anti-gaming
  direction.
- Project/certificate visuals fall back to generated gradient panels; the
  hero portrait is a separate replaceable photographic asset, not an
  embedded or shader-generated face.
- No invented clients, testimonials, revenue, or statistics anywhere.
