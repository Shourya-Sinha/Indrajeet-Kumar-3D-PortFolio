"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import * as THREE from "three";
import { Loader2, MousePointer2, Zap } from "lucide-react";
import { visualConfig, PARTICLE_MODES } from "@/config/visualConfig";
import { useParticlePortrait } from "@/hooks/useParticlePortrait";

/**
 * Interactive particle portrait — a real photograph reconstructed from
 * thousands of GPU-animated particles.
 *
 *  - NORMAL: particles form the photographic portrait
 *  - HOVER: cursor repulsion with smooth distance falloff (raycast to z=0 plane)
 *  - SCATTER: one-shot dispersion that reforms
 *  - SCROLL TRANSFORM: GSAP scroll progress morphs the face into a structure
 *  - Modes: STRUCTURE (torus knot) / RIPPLES (waves) / NETWORK (sphere + links)
 *
 * All per-frame animation happens in the vertex shader — no CPU position
 * updates. Replace the photo at `visualConfig.portraitImage` to change
 * the face; no code changes needed.
 */

const VERTEX_SHADER = /* glsl */ `
  attribute vec3 aTarget;
  attribute vec3 aScrollTarget;
  attribute vec3 aColor;
  attribute float aSize;
  attribute float aRandom;

  uniform float uTime;
  uniform float uMorph;
  uniform float uScrollMorph;
  uniform vec3 uMouse;
  uniform float uMouseStrength;
  uniform float uScatter;
  uniform float uRipple;
  uniform float uFade;
  uniform float uReveal;
  uniform float uPixelRatio;
  uniform float uSizeScale;

  varying vec3 vColor;
  varying float vAlpha;

  void main() {
    vec3 pos = mix(position, aTarget, uMorph);
    // Scroll-driven transition to an organized torus-knot structure.
    // Kept independent from mode morphing so portrait mode actually transforms.
    pos = mix(pos, aScrollTarget, uScrollMorph);

    // Gentle idle drift (breathing)
    pos.x += sin(uTime * 0.45 + aRandom * 6.2831) * 0.018;
    pos.y += cos(uTime * 0.38 + aRandom * 6.2831) * 0.016;

    // RIPPLES mode: concentric waves + cursor ripple
    if (uRipple > 0.001) {
      float d = length(pos.xy);
      float wave = sin(d * 5.5 - uTime * 2.4) * 0.5 + 0.5;
      pos.z += wave * 0.4 * uRipple;
      float md = distance(pos.xy, uMouse.xy);
      pos.z += sin(md * 9.0 - uTime * 3.2) * 0.22 * exp(-md * 1.1) * uRipple;
    }

    // Cursor repulsion with smooth falloff
    vec3 toMouse = pos - uMouse;
    float dist = length(toMouse);
    float influence = 1.0 - smoothstep(0.0, 1.7, dist);
    pos += normalize(toMouse + vec3(0.0001)) * influence * uMouseStrength * 0.55;

    // Scroll reveal: particles begin as a dispersed cloud and converge into
    // the actual photographic silhouette as the section enters view.
    if (uReveal < 0.999) {
      vec3 revealDir = normalize(vec3(
        fract(aRandom * 12.9898) - 0.5,
        fract(aRandom * 78.233) - 0.5,
        fract(aRandom * 37.719) - 0.5
      ) + vec3(0.0001));
      pos += revealDir * (1.0 - uReveal) * 2.2;
    }

    // Scatter burst
    if (uScatter > 0.001) {
      vec3 dir = normalize(vec3(
        fract(aRandom * 12.9898) - 0.5,
        fract(aRandom * 78.233) - 0.5,
        fract(aRandom * 37.719) - 0.5
      ) + vec3(0.0001));
      pos += dir * uScatter * 2.4;
    }

    // Tint toward the accent palette as the portrait morphs
    vec3 accent = mix(vec3(0.13, 0.83, 0.93), vec3(0.55, 0.36, 0.96), fract(aRandom * 5.7));
    vColor = mix(aColor, accent, uMorph * 0.5);

    vec4 mvPosition = modelViewMatrix * vec4(pos, 1.0);
    gl_PointSize = aSize * uPixelRatio * uSizeScale * (140.0 / -mvPosition.z);
    float revealOpacity = mix(0.5, 1.0, smoothstep(0.0, 0.85, uReveal));
    vAlpha = 0.92 * uFade * revealOpacity;
    gl_Position = projectionMatrix * mvPosition;
  }
`;

const FRAGMENT_SHADER = /* glsl */ `
  varying vec3 vColor;
  varying float vAlpha;

  void main() {
    float d = length(gl_PointCoord - vec2(0.5));
    float alpha = (1.0 - smoothstep(0.1, 0.5, d)) * vAlpha;
    if (alpha < 0.02) discard;
    gl_FragColor = vec4(vColor, alpha);
  }
`;

const LINE_VERTEX_SHADER = /* glsl */ `
  uniform float uTime;
  varying float vPulse;
  void main() {
    float phase = length(position) * 4.2;
    vPulse = 0.34 + 0.66 * pow(max(0.0, sin(phase - uTime * 1.7)), 7.0);
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const LINE_FRAGMENT_SHADER = /* glsl */ `
  uniform float uOpacity;
  varying float vPulse;
  void main() {
    gl_FragColor = vec4(0.40, 0.88, 0.96, uOpacity * vPulse);
  }
`;

interface PointerState {
  x: number;
  y: number;
  active: boolean;
}

function PortraitPoints({
  geometry,
  lineGeometry,
  mode,
  scrollProgressRef,
  revealProgressRef,
  pointerRef,
  scatterRef,
  reducedMotion,
}: {
  geometry: THREE.BufferGeometry;
  lineGeometry: THREE.BufferGeometry;
  mode: string;
  scrollProgressRef: { current: number };
  revealProgressRef?: { current: number };
  pointerRef: React.RefObject<PointerState>;
  scatterRef: { current: number };
  reducedMotion: boolean;
}) {
  const group = useRef<THREE.Group>(null);
  const { camera, gl } = useThree();

  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: VERTEX_SHADER,
        fragmentShader: FRAGMENT_SHADER,
        transparent: true,
        depthWrite: false,
        blending: THREE.NormalBlending,
        uniforms: {
          uTime: { value: 0 },
          uMorph: { value: 0 },
          uScrollMorph: { value: 0 },
          uMouse: { value: new THREE.Vector3(0, 0, 0) },
          uMouseStrength: { value: 0 },
          uScatter: { value: 0 },
          uRipple: { value: 0 },
          uFade: { value: 1 },
          uReveal: { value: revealProgressRef ? 0 : 1 },
          uPixelRatio: { value: 1 },
          uSizeScale: { value: 0.052 },
        },
      }),
    [revealProgressRef]
  );

  const lineMaterial = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: LINE_VERTEX_SHADER,
        fragmentShader: LINE_FRAGMENT_SHADER,
        transparent: true,
        depthWrite: false,
        uniforms: {
          uTime: { value: 0 },
          uOpacity: { value: 0 },
        },
      }),
    []
  );

  useEffect(() => {
    return () => {
      material.dispose();
      lineMaterial.dispose();
    };
  }, [material, lineMaterial]);

  const state = useRef({
    morph: 0,
    ripple: 0,
    reveal: revealProgressRef ? 0 : 1,
    mouseStrength: 0,
    time: 0,
    mouseWorld: new THREE.Vector3(0, 0, 0),
    ray: new THREE.Vector3(),
    dir: new THREE.Vector3(),
    local: new THREE.Vector3(),
  });

  useFrame((_, delta) => {
    const s = state.current;
    const u = material.uniforms;
    u.uPixelRatio.value = gl.getPixelRatio();
    const scroll = reducedMotion || revealProgressRef ? 0 : scrollProgressRef.current;
    const revealTarget = reducedMotion
      ? 1
      : revealProgressRef
        ? THREE.MathUtils.clamp(revealProgressRef.current, 0, 1)
        : 1;
    s.reveal = reducedMotion ? revealTarget : THREE.MathUtils.damp(s.reveal, revealTarget, 5.5, delta);
    u.uReveal.value = s.reveal;

    if (!reducedMotion) s.time += delta;
    u.uTime.value = s.time;

    // Mode changes morph to their selected formation. Scroll has its own
    // GPU target so portrait mode can transform cinematically without a mode click.
    const morphTarget = mode === "portrait" ? 0 : 1;
    s.morph = reducedMotion
      ? morphTarget
      : THREE.MathUtils.damp(s.morph, morphTarget, 2.6, delta);
    u.uMorph.value = s.morph;
    const scrollMorphTarget = mode === "portrait" ? scroll : 0;
    u.uScrollMorph.value = reducedMotion ? 0 : scrollMorphTarget;

    const rippleTarget = mode === "ripples" ? 1 : 0;
    s.ripple = THREE.MathUtils.damp(s.ripple, rippleTarget, 3.2, delta);
    u.uRipple.value = s.ripple;

    // Scatter decay (disperse → reform)
    scatterRef.current *= Math.pow(0.02, delta); // fast ease-out
    if (scatterRef.current < 0.001) scatterRef.current = 0;
    u.uScatter.value = scatterRef.current;

    // Cinematic fade as the hero scrolls away
    u.uFade.value = 1 - scroll * 0.3;

    // Mouse raycast → world point on the z=0 plane → local space
    const pointer = pointerRef.current;
    const strengthTarget = pointer && pointer.active && !reducedMotion ? 1 : 0;
    s.mouseStrength = THREE.MathUtils.damp(s.mouseStrength, strengthTarget, 6, delta);
    u.uMouseStrength.value = s.mouseStrength;

    if (pointer && pointer.active) {
      s.ray.set(pointer.x, pointer.y, 0.5).unproject(camera);
      s.dir.copy(s.ray).sub(camera.position).normalize();
      const t = -camera.position.z / s.dir.z;
      s.mouseWorld.copy(camera.position).addScaledVector(s.dir, t);
      if (group.current) {
        s.local.copy(s.mouseWorld);
        group.current.worldToLocal(s.local);
        u.uMouse.value.copy(s.local);
      }
    }

    // Camera: scroll dolly + mouse parallax (group rotation)
    camera.position.z = visualConfig.camera.z - scroll * visualConfig.camera.scrollDolly;
    if (group.current) {
      const targetY = (pointer && pointer.active ? pointer.x * visualConfig.camera.parallaxY : 0) + scroll * 0.45;
      const targetX = pointer && pointer.active ? -pointer.y * visualConfig.camera.parallaxX : 0;
      group.current.rotation.y = THREE.MathUtils.damp(group.current.rotation.y, targetY, 2.4, delta);
      group.current.rotation.x = THREE.MathUtils.damp(group.current.rotation.x, targetX, 2.4, delta);
    }

    // Network links fade/pulse only in network mode.
    lineMaterial.uniforms.uTime.value = s.time;
    const lineTarget = mode === "network" ? s.morph * 0.45 : 0;
    lineMaterial.uniforms.uOpacity.value = THREE.MathUtils.damp(
      lineMaterial.uniforms.uOpacity.value,
      lineTarget,
      3.5,
      delta
    );

  });

  return (
    <group ref={group}>
      <points geometry={geometry} material={material} frustumCulled={false} />
      <lineSegments geometry={lineGeometry} material={lineMaterial} frustumCulled={false} />
    </group>
  );
}

export interface ParticlePortraitProps {
  scrollProgressRef: { current: number };
  /** When supplied, particles assemble from a dispersed silhouette as this scroll ref reaches 1. */
  revealProgressRef?: { current: number };
  showModeControls?: boolean;
  showHints?: boolean;
}

export function ParticlePortrait({
  scrollProgressRef,
  revealProgressRef,
  showModeControls = true,
  showHints = true,
}: ParticlePortraitProps) {
  const [isMobile, setIsMobile] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);
  const [webglFailed, setWebglFailed] = useState(false);
  const pointerRef = useRef<PointerState>({ x: 0, y: 0, active: false });
  const containerRef = useRef<HTMLDivElement>(null);

  const { data, ready, error, mode, setMode, scatter, scatterRef } =
    useParticlePortrait(isMobile);

  useEffect(() => {
    const mqMobile = window.matchMedia("(max-width: 640px)");
    const mqMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => {
      setIsMobile(mqMobile.matches);
      setReducedMotion(mqMotion.matches);
    };
    update();
    mqMobile.addEventListener("change", update);
    mqMotion.addEventListener("change", update);
    return () => {
      mqMobile.removeEventListener("change", update);
      mqMotion.removeEventListener("change", update);
    };
  }, []);

  useEffect(() => {
    // WebGL availability probe for the static fallback.
    try {
      const canvas = document.createElement("canvas");
      const gl =
        canvas.getContext("webgl2") || canvas.getContext("webgl");
      if (!gl) setWebglFailed(true);
    } catch {
      setWebglFailed(true);
    }
  }, []);

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const el = containerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    pointerRef.current = {
      x: ((e.clientX - rect.left) / rect.width) * 2 - 1,
      y: -(((e.clientY - rect.top) / rect.height) * 2 - 1),
      active: true,
    };
  };

  const handlePointerLeave = () => {
    pointerRef.current = { ...pointerRef.current, active: false };
  };

  // Static fallback: original photograph (WebGL unavailable / load error)
  if (webglFailed || error) {
    return (
      <div className="relative h-full w-full overflow-hidden rounded-3xl border border-white/10">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={visualConfig.portraitImage}
          alt="Portrait of Indrajeet Kumar"
          className="h-full w-full object-contain"
        />
        <div aria-hidden="true" className="absolute inset-0 bg-gradient-to-t from-[#07090D]/60 to-transparent" />
      </div>
    );
  }

  return (
      <div
      ref={containerRef}
      className={`relative h-full w-full select-none ${revealProgressRef ? "touch-pan-y" : "touch-none"}`}
      onPointerMove={handlePointerMove}
      onPointerLeave={handlePointerLeave}
      role="group"
      aria-label={showModeControls ? "Interactive particle portrait with selectable visual modes" : "Portrait of Indrajeet Kumar forming from animated particles"}
    >
      <Canvas
        dpr={[1, 1.75]}
        camera={{ position: [0, 0, visualConfig.camera.z], fov: visualConfig.camera.fov }}
        gl={{ antialias: true, alpha: true, powerPreference: "high-performance" }}
        onError={() => setWebglFailed(true)}
      >
        {data && (
          <PortraitPoints
            geometry={data.geometry}
            lineGeometry={data.lineGeometry}
            mode={mode}
            scrollProgressRef={scrollProgressRef}
            revealProgressRef={revealProgressRef}
            pointerRef={pointerRef}
            scatterRef={scatterRef}
            reducedMotion={reducedMotion}
          />
        )}
      </Canvas>

      {/* Loading state */}
      {!ready && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-3">
          <Loader2 className="h-8 w-8 animate-spin text-cyan-300" aria-hidden="true" />
          <p className="font-mono text-[11px] uppercase tracking-[0.22em] text-slate-400">
            Reconstructing portrait…
          </p>
        </div>
      )}

      {/* Hint */}
      {showHints && (
        <div className="pointer-events-none absolute left-4 top-4 flex items-center gap-2 rounded-full border border-white/12 bg-black/50 px-3 py-1.5 text-[11px] font-medium text-slate-200 backdrop-blur-md">
          <MousePointer2 className="h-3.5 w-3.5 text-cyan-300" aria-hidden="true" />
          Move cursor · Scroll to transform
        </div>
      )}

      {/* Particle count */}
      {ready && data && (
        <div className="pointer-events-none absolute right-4 top-4 rounded-full border border-cyan-300/25 bg-cyan-400/10 px-3 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-cyan-200 backdrop-blur-md">
          {data.count.toLocaleString()} particles
        </div>
      )}

      {/* Mode controls */}
      {showModeControls && (
        <div className="absolute bottom-4 left-1/2 flex -translate-x-1/2 flex-wrap items-center justify-center gap-1.5 rounded-full border border-white/12 bg-black/55 p-1.5 backdrop-blur-md">
        {PARTICLE_MODES.map((m) => {
          const active = mode === m.id;
          return (
            <button
              key={m.id}
              type="button"
              disabled={!ready}
              aria-pressed={active}
              onClick={() => setMode(m.id)}
              className={`rounded-full px-3.5 py-2 font-mono text-[11px] font-semibold uppercase tracking-wider transition-all duration-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 disabled:opacity-40 ${
                active
                  ? "bg-gradient-to-r from-cyan-400 to-sky-500 text-slate-950 shadow-[0_4px_18px_rgba(34,211,238,0.35)]"
                  : "text-slate-300 hover:bg-white/[0.08] hover:text-white"
              }`}
            >
              {m.label}
            </button>
          );
        })}
        <button
          type="button"
          disabled={!ready || reducedMotion}
          onClick={scatter}
          aria-label="Scatter particles"
          className="inline-flex items-center gap-1.5 rounded-full border border-violet-300/30 bg-violet-400/10 px-3.5 py-2 font-mono text-[11px] font-semibold uppercase tracking-wider text-violet-200 transition-all duration-300 hover:bg-violet-400/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-300 disabled:opacity-40"
        >
          <Zap className="h-3.5 w-3.5" aria-hidden="true" />
          Scatter
        </button>
        </div>
      )}
    </div>
  );
}
