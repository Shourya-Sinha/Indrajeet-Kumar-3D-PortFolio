"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { visualConfig, type ParticleMode } from "@/config/visualConfig";

/**
 * Loads the portrait photograph, samples its pixels on an offscreen canvas,
 * and builds the BufferGeometry used by the particle portrait:
 *
 *   position          — portrait layout (x, y from image, z from brightness)
 *   aTarget           — morph destination (structure / ripples / network)
 *   aColor            — sampled RGB color
 *   aSize             — per-particle size
 *   aRandom           — per-particle seed for shader variation
 *
 * Also builds the network-mode connection lines. All heavy work happens
 * once at load; per-frame animation is done entirely on the GPU.
 */

/** Deterministic PRNG so layouts are stable between renders. */
function mulberry32(seed: number) {
  return function () {
    let t = (seed += 0x6d2b79f5);
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export interface ParticlePortraitData {
  geometry: THREE.BufferGeometry;
  lineGeometry: THREE.BufferGeometry;
  count: number;
}

export interface UseParticlePortraitResult {
  data: ParticlePortraitData | null;
  ready: boolean;
  error: boolean;
  mode: ParticleMode;
  setMode: (mode: ParticleMode) => void;
  /** Shared scroll-progress ref (0..1), updated by GSAP ScrollTrigger. */
  scrollProgressRef: { current: number };
  /** Trigger a one-shot scatter burst (particles disperse, then reform). */
  scatter: () => void;
  scatterRef: { current: number };
}

interface SampledParticle {
  x: number;
  y: number;
  z: number;
  r: number;
  g: number;
  b: number;
  size: number;
  random: number;
}

function samplePortrait(
  img: HTMLImageElement,
  isMobile: boolean
): SampledParticle[] {
  const cfg = visualConfig.sampling;
  const width = isMobile ? cfg.mobileWidth : cfg.desktopWidth;
  const height = Math.max(1, Math.round(width * (img.naturalHeight / img.naturalWidth)));
  const step = isMobile ? cfg.stepMobile : cfg.stepDesktop;

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
  ctx.drawImage(img, 0, 0, width, height);
  const { data } = ctx.getImageData(0, 0, width, height);

  const hasAlphaMask = data.some((value, index) => index % 4 === 3 && value < 250);
  const px = (x: number, y: number) => {
    const i = (y * width + x) * 4;
    return [data[i] / 255, data[i + 1] / 255, data[i + 2] / 255, data[i + 3] / 255];
  };

  // For transparent cutouts, alpha is the foreground mask. Otherwise infer
  // a simple background tone from the corners of the photographic source.
  const corners = [
    px(0, 0),
    px(width - 1, 0),
    px(0, height - 1),
    px(width - 1, height - 1),
  ].filter((pixel) => pixel[3] > 0.2);
  const bg = corners.length
    ? corners.reduce(
        (acc, c) => [
          acc[0] + c[0] / corners.length,
          acc[1] + c[1] / corners.length,
          acc[2] + c[2] / corners.length,
        ],
        [0, 0, 0]
      )
    : [0, 0, 0];

  const rand = mulberry32(1337);
  const raw: { x: number; y: number; z: number; r: number; g: number; b: number; size: number; random: number }[] = [];

  for (let y = 0; y < height; y += step) {
    for (let x = 0; x < width; x += step) {
      const [r, g, b, alpha] = px(x, y);
      if (hasAlphaMask && alpha < 0.08) continue;
      const dist = Math.hypot(r - bg[0], g - bg[1], b - bg[2]);
      if (!hasAlphaMask && dist < cfg.backgroundThreshold) continue; // inferred background

      const brightness = 0.2126 * r + 0.7152 * g + 0.0722 * b;
      const lift = (c: number) => Math.pow(c, cfg.brightnessLift);
      raw.push({
        x,
        y,
        z: (brightness - 0.45) * visualConfig.particle.depthStrength * 8 + (rand() - 0.5) * 0.06,
        r: lift(r),
        g: lift(g),
        b: lift(b),
        size:
          visualConfig.particle.baseSize *
          (0.72 + brightness * 0.55) *
          (0.8 + rand() * 0.45) *
          visualConfig.particle.sizeVariance *
          0.5,
        random: rand(),
      });
    }
  }

  if (!raw.length) return [];

  // Normalize to the configured target height, preserving aspect ratio.
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const p of raw) {
    minX = Math.min(minX, p.x);
    maxX = Math.max(maxX, p.x);
    minY = Math.min(minY, p.y);
    maxY = Math.max(maxY, p.y);
  }
  const cx = (minX + maxX) / 2;
  const cy = (minY + maxY) / 2;
  const scale = visualConfig.particle.targetHeight / Math.max(maxY - minY, 1);

  return raw.map((p) => ({
    x: (p.x - cx) * scale,
    y: (cy - p.y) * scale,
    z: p.z,
    r: p.r,
    g: p.g,
    b: p.b,
    size: p.size,
    random: p.random,
  }));
}

/* ------------------------------------------------------------------ */
/* Morph target generators                                             */
/* ------------------------------------------------------------------ */

function structureTarget(i: number, count: number, out: Float32Array) {
  // Torus knot (p=2, q=3) — an organized, architectural formation.
  const rand = mulberry32(42 + i);
  const t = (i / count) * Math.PI * 2 * 3;
  const p = 2;
  const q = 3;
  const R = 1.05;
  const r = 0.42;
  const jitter = 0.05;
  const x = (R + r * Math.cos(q * t)) * Math.cos(p * t);
  const y = (R + r * Math.cos(q * t)) * Math.sin(p * t);
  const z = r * Math.sin(q * t);
  const s = visualConfig.morph.structureScale;
  out[i * 3] = x * s + (rand() - 0.5) * jitter;
  out[i * 3 + 1] = y * s + (rand() - 0.5) * jitter;
  out[i * 3 + 2] = z * s + (rand() - 0.5) * jitter;
}

function ripplesTarget(i: number, count: number, out: Float32Array, particles: SampledParticle[]) {
  // Flat, slightly spread grid — waves are added in the shader.
  const s = visualConfig.morph.ripplesSpread;
  out[i * 3] = particles[i].x * s;
  out[i * 3 + 1] = particles[i].y * s;
  out[i * 3 + 2] = 0;
}

function networkTarget(i: number, count: number, out: Float32Array) {
  // Fibonacci sphere — even, connected-looking distribution.
  const golden = Math.PI * (3 - Math.sqrt(5));
  const y = 1 - (i / (count - 1)) * 2;
  const radiusAtY = Math.sqrt(Math.max(0, 1 - y * y));
  const theta = golden * i;
  const R = visualConfig.morph.networkRadius;
  out[i * 3] = Math.cos(theta) * radiusAtY * R;
  out[i * 3 + 1] = y * R;
  out[i * 3 + 2] = Math.sin(theta) * radiusAtY * R;
}

function buildNetworkLines(targets: Float32Array, count: number): THREE.BufferGeometry {
  // Connect a subset of nodes to their nearest neighbours.
  const stride = Math.max(1, Math.floor(count / 260));
  const nodes: number[] = [];
  for (let i = 0; i < count; i += stride) nodes.push(i);

  const positions: number[] = [];
  for (const a of nodes) {
    const ax = targets[a * 3];
    const ay = targets[a * 3 + 1];
    const az = targets[a * 3 + 2];
    const dists: { idx: number; d: number }[] = [];
    for (const b of nodes) {
      if (b === a) continue;
      const dx = targets[b * 3] - ax;
      const dy = targets[b * 3 + 1] - ay;
      const dz = targets[b * 3 + 2] - az;
      dists.push({ idx: b, d: dx * dx + dy * dy + dz * dz });
    }
    dists.sort((p, q) => p.d - q.d);
    for (const { idx } of dists.slice(0, 2)) {
      positions.push(ax, ay, az, targets[idx * 3], targets[idx * 3 + 1], targets[idx * 3 + 2]);
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  return geo;
}

/* ------------------------------------------------------------------ */
/* Hook                                                                */
/* ------------------------------------------------------------------ */

export function useParticlePortrait(isMobile: boolean): UseParticlePortraitResult {
  const [data, setData] = useState<ParticlePortraitData | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState(false);
  const [mode, setModeState] = useState<ParticleMode>("portrait");
  const scrollProgressRef = useRef(0);
  const scatterRef = useRef(0);
  const particlesRef = useRef<SampledParticle[]>([]);
  const geometryRef = useRef<THREE.BufferGeometry | null>(null);
  const lineGeometryRef = useRef<THREE.BufferGeometry | null>(null);

  useEffect(() => {
    let cancelled = false;
    const img = new Image();
    img.src = visualConfig.portraitImage;
    img.onload = () => {
      if (cancelled) return;
      try {
        const particles = samplePortrait(img, isMobile);
        if (!particles.length) {
          setError(true);
          return;
        }
        particlesRef.current = particles;
        const count = particles.length;

        const positions = new Float32Array(count * 3);
        const targets = new Float32Array(count * 3);
        const scrollTargets = new Float32Array(count * 3);
        const colors = new Float32Array(count * 3);
        const sizes = new Float32Array(count);
        const randoms = new Float32Array(count);

        particles.forEach((p, i) => {
          positions[i * 3] = p.x;
          positions[i * 3 + 1] = p.y;
          positions[i * 3 + 2] = p.z;
          targets[i * 3] = p.x;
          targets[i * 3 + 1] = p.y;
          targets[i * 3 + 2] = p.z;
          colors[i * 3] = p.r;
          colors[i * 3 + 1] = p.g;
          colors[i * 3 + 2] = p.b;
          sizes[i] = p.size;
          randoms[i] = p.random;
        });

        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
        geometry.setAttribute("aTarget", new THREE.BufferAttribute(targets, 3));
        geometry.setAttribute("aColor", new THREE.BufferAttribute(colors, 3));
        geometry.setAttribute("aSize", new THREE.BufferAttribute(sizes, 1));
        geometry.setAttribute("aRandom", new THREE.BufferAttribute(randoms, 1));
        geometryRef.current = geometry;

        // Network targets + connection lines (built once).
        const networkTargets = new Float32Array(count * 3);
        for (let i = 0; i < count; i++) {
          networkTarget(i, count, networkTargets);
          structureTarget(i, count, scrollTargets);
        }
        geometry.setAttribute("aScrollTarget", new THREE.BufferAttribute(scrollTargets, 3));
        const lineGeometry = buildNetworkLines(networkTargets, count);
        lineGeometryRef.current = lineGeometry;

        setData({ geometry, lineGeometry, count });
        setReady(true);
      } catch {
        setError(true);
      }
    };
    img.onerror = () => {
      if (!cancelled) setError(true);
    };

    return () => {
      cancelled = true;
      geometryRef.current?.dispose();
      lineGeometryRef.current?.dispose();
      geometryRef.current = null;
      lineGeometryRef.current = null;
    };
  }, [isMobile]);

  const setMode = useCallback((next: ParticleMode) => {
    setModeState(next);
    const geometry = geometryRef.current;
    const particles = particlesRef.current;
    if (!geometry || !particles.length) return;

    const count = particles.length;
    const targets = geometry.getAttribute("aTarget") as THREE.BufferAttribute;
    const arr = targets.array as Float32Array;

    if (next === "structure") {
      for (let i = 0; i < count; i++) structureTarget(i, count, arr);
    } else if (next === "ripples") {
      for (let i = 0; i < count; i++) ripplesTarget(i, count, arr, particles);
    } else if (next === "network") {
      for (let i = 0; i < count; i++) networkTarget(i, count, arr);
    } else {
      // portrait — reform back to the photographic layout
      particles.forEach((p, i) => {
        arr[i * 3] = p.x;
        arr[i * 3 + 1] = p.y;
        arr[i * 3 + 2] = p.z;
      });
    }
    targets.needsUpdate = true;
  }, []);

  const scatter = useCallback(() => {
    scatterRef.current = 1;
  }, []);

  return { data, ready, error, mode, setMode, scrollProgressRef, scatter, scatterRef };
}
