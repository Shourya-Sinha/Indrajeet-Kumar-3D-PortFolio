/**
 * Visual configuration for the interactive particle portrait.
 *
 * To use your own photograph later, simply replace the image file at
 * `portraitImage` (same filename) — no code changes required.
 */

export type ParticleMode = "portrait" | "structure" | "ripples" | "network";

export const visualConfig = {
  /** Portrait photograph sampled into particles. Replace this file to change the face. */
  portraitImage: "/images/indrajeet-particle-portrait.png",

  /** Pixel sampling settings (offscreen canvas). */
  sampling: {
    /** About 80k visible portrait samples at full width; mobile keeps a ~35k budget. */
    desktopWidth: 330,
    mobileWidth: 220,
    stepDesktop: 1,
    stepMobile: 1,
    /** Pixels closer than this (RGB distance 0..1) to the corner background are skipped. */
    backgroundThreshold: 0.1,
    /** Gamma lift applied to sampled colors so dark clothing stays visible. */
    brightnessLift: 0.78,
  },

  /** Particle appearance. */
  particle: {
    baseSize: 2.6,
    sizeVariance: 1.5,
    /** Depth displacement from image brightness (subtle 3D approximation). */
    depthStrength: 0.38,
    /** Normalized height of the portrait in world units. */
    targetHeight: 3.4,
  },

  /** Cursor interaction. */
  interaction: {
    /** World-space radius of cursor influence. */
    mouseRadius: 1.7,
    /** Maximum displacement force. */
    mouseForce: 0.55,
    /** How quickly mouse strength eases in/out (0..1 per frame). */
    strengthLerp: 0.07,
  },

  /** Camera. */
  camera: {
    z: 6.4,
    fov: 40,
    scrollDolly: 1.3,
    parallaxY: 0.3,
    parallaxX: 0.14,
  },

  /** Morph targets. */
  morph: {
    structureScale: 1.55,
    networkRadius: 1.75,
    ripplesSpread: 1.18,
  },
} as const;

export const PARTICLE_MODES: { id: ParticleMode; label: string }[] = [
  { id: "portrait", label: "Portrait" },
  { id: "structure", label: "Structure" },
  { id: "ripples", label: "Ripples" },
  { id: "network", label: "Network" },
];
