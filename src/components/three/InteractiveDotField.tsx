"use client";

import { useEffect, useRef } from "react";
import * as THREE from "three";

const fireVertex = `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const fireFragment = `
  precision highp float;
  varying vec2 vUv;
  uniform float uPointerActive;
  uniform float uTime;

  float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 345.45));
    p += dot(p, p + 34.345);
    return fract(p.x * p.y);
  }

  float noise21(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash21(i), hash21(i + vec2(1.0, 0.0)), f.x),
               mix(hash21(i + vec2(0.0, 1.0)), hash21(i + vec2(1.0, 1.0)), f.x), f.y);
  }

  float fbm(vec2 p) {
    float value = 0.0;
    float amplitude = 0.5;
    for (int i = 0; i < 4; i++) {
      value += amplitude * noise21(p);
      p = p * 2.03 + vec2(7.1, 3.7);
      amplitude *= 0.5;
    }
    return value;
  }

  void main() {
    vec2 uv = vUv;
    float t = uTime;
    vec2 q = (uv - vec2(0.5)) * vec2(1.55, 1.08);
    float turbulence = fbm(uv * vec2(4.5, 7.0) + vec2(t * 0.10, -t * 0.23));
    float warp = (turbulence - 0.46) * 0.30;
    q.x += warp + sin(q.y * 7.0 + t * 0.8) * 0.025;
    q.y += warp * 0.42;

    float radial = exp(-dot(q * vec2(1.12, 0.92), q * vec2(1.12, 0.92)) * 8.2);
    float streakNoise = fbm(vec2(q.x * 5.0 + 2.2, q.y * 3.0 - t * 0.36));
    float flame = radial * (0.58 + streakNoise * 0.78);
    float tongueA = exp(-abs(q.x + sin(q.y * 5.0 - t * 0.8) * 0.10) * 11.0) * exp(-abs(q.y + 0.13) * 3.4);
    float tongueB = exp(-abs(q.x - 0.16 + cos(q.y * 6.0 + t * 0.62) * 0.09) * 15.0) * exp(-abs(q.y - 0.12) * 4.1);
    flame += (tongueA + tongueB) * radial * 0.18;

    float pointerBoost = 0.72 + uPointerActive * 0.4;
    float heat = clamp(flame * pointerBoost, 0.0, 1.3);
    vec3 ember = vec3(0.27, 0.025, 0.010);
    vec3 redOrange = vec3(0.92, 0.105, 0.018);
    vec3 hotOrange = vec3(1.0, 0.40, 0.10);
    vec3 paleCore = vec3(1.0, 0.70, 0.36);
    vec3 color = mix(ember, redOrange, smoothstep(0.04, 0.50, heat));
    color = mix(color, hotOrange, smoothstep(0.34, 0.90, heat));
    color = mix(color, paleCore, smoothstep(0.83, 1.18, heat));
    float alpha = clamp(heat * 0.30 + smoothstep(0.48, 1.12, heat) * 0.12, 0.0, 0.39);
    gl_FragColor = vec4(color, alpha);
  }
`;

const dotVertex = `
  attribute float aSize;
  attribute float aSeed;
  attribute float aPhase;
  uniform vec2 uPointer;
  uniform float uPointerActive;
  uniform float uTime;
  uniform float uPixelRatio;
  varying float vSeed;
  varying float vInfluence;
  varying float vTwinkle;
  void main() {
    vec2 p = position.xy;
    vec2 delta = p - uPointer;
    float distanceToPointer = length(delta);
    float influence = exp(-distanceToPointer * distanceToPointer * 10.0) * uPointerActive;
    vec2 direction = normalize(delta + vec2(0.0001));
    p += direction * influence * 0.026;
    p += vec2(sin(uTime * 0.45 + aPhase), cos(uTime * 0.38 + aPhase)) * 0.0012;
    gl_Position = vec4(p, 0.0, 1.0);
    gl_PointSize = aSize * uPixelRatio * (1.0 + influence * 0.9);
    vSeed = aSeed;
    vInfluence = influence;
    vTwinkle = 0.65 + 0.35 * sin(uTime * (0.7 + aSeed) + aPhase);
  }
`;

const dotFragment = `
  precision highp float;
  varying float vSeed;
  varying float vInfluence;
  varying float vTwinkle;
  void main() {
    float radius = length(gl_PointCoord - vec2(0.5));
    float core = 1.0 - smoothstep(0.08, 0.48, radius);
    float halo = 1.0 - smoothstep(0.16, 0.50, radius);
    vec3 dust = vec3(0.70, 0.69, 0.66);
    vec3 ember = vec3(1.0, 0.30, 0.09);
    vec3 color = mix(dust, ember, clamp(vInfluence * 1.35, 0.0, 1.0));
    float alpha = (0.19 + vSeed * 0.27) * vTwinkle;
    alpha *= max(core, halo * 0.24);
    alpha += vInfluence * halo * 0.32;
    gl_FragColor = vec4(color, alpha);
  }
`;

function makeDotGeometry(width: number, height: number) {
  const spacing = width < 700 ? 28 : 32;
  const columns = Math.max(14, Math.ceil(width / spacing));
  const rows = Math.max(18, Math.ceil(height / spacing));
  const count = columns * rows;
  const positions = new Float32Array(count * 3);
  const sizes = new Float32Array(count);
  const seeds = new Float32Array(count);
  const phases = new Float32Array(count);

  for (let row = 0; row < rows; row += 1) {
    for (let column = 0; column < columns; column += 1) {
      const i = row * columns + column;
      const x = (column + 0.18 + Math.random() * 0.64) / columns;
      const y = (row + 0.18 + Math.random() * 0.64) / rows;
      positions[i * 3] = x * 2 - 1;
      positions[i * 3 + 1] = 1 - y * 2;
      positions[i * 3 + 2] = 0;
      sizes[i] = 0.75 + Math.random() * 1.45;
      seeds[i] = Math.random();
      phases[i] = Math.random() * Math.PI * 2;
    }
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute("aSize", new THREE.BufferAttribute(sizes, 1));
  geometry.setAttribute("aSeed", new THREE.BufferAttribute(seeds, 1));
  geometry.setAttribute("aPhase", new THREE.BufferAttribute(phases, 1));
  return geometry;
}

/** Shared, transparent Three.js star/ember field for the public-facing site. */
export function InteractiveDotField() {
  const hostRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ alpha: true, antialias: false, powerPreference: "low-power" });
    } catch {
      host.classList.add("is-fallback");
      return;
    }

    host.classList.remove("is-fallback");
    renderer.setClearColor(0x000000, 0);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, window.innerWidth < 700 ? 1 : 1.35));
    renderer.domElement.setAttribute("aria-hidden", "true");
    host.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 5);
    camera.position.z = 1;
    const pointer = new THREE.Vector2(0.5, 0.52);
    const targetPointer = new THREE.Vector2(0.5, 0.52);
    const shared = {
      uPointer: { value: new THREE.Vector2(0, 0) },
      uPointerActive: { value: 0 },
      uTime: { value: 0 },
    };
    const fireUniforms = {
      uPointerActive: shared.uPointerActive,
      uTime: shared.uTime,
    };
    const fire = new THREE.Mesh(
      new THREE.PlaneGeometry(2.2, 1.2),
      new THREE.ShaderMaterial({
        uniforms: fireUniforms,
        vertexShader: fireVertex,
        fragmentShader: fireFragment,
        transparent: true,
        depthTest: false,
        depthWrite: false,
      })
    );
    fire.renderOrder = 0;
    scene.add(fire);

    const pointMaterial = new THREE.ShaderMaterial({
      uniforms: {
        ...shared,
        uPixelRatio: { value: renderer.getPixelRatio() },
      },
      vertexShader: dotVertex,
      fragmentShader: dotFragment,
      transparent: true,
      depthTest: false,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    let dotGeometry: THREE.BufferGeometry | undefined;
    let dots: THREE.Points<THREE.BufferGeometry, THREE.ShaderMaterial> | undefined;

    const resize = () => {
      const width = window.innerWidth;
      const height = window.innerHeight;
      renderer.setSize(width, height, false);
      const aspect = width / Math.max(height, 1);
      camera.left = -aspect;
      camera.right = aspect;
      camera.top = 1;
      camera.bottom = -1;
      camera.updateProjectionMatrix();
      if (dotGeometry) dotGeometry.dispose();
      dotGeometry = makeDotGeometry(width, height);
      if (dots) scene.remove(dots);
      dots = new THREE.Points(dotGeometry, pointMaterial);
      dots.renderOrder = 1;
      scene.add(dots);
    };

    let activeUntil = 0;
    const onPointerMove = (event: PointerEvent) => {
      if (reducedMotion) return;
      targetPointer.set(event.clientX / window.innerWidth, 1 - event.clientY / window.innerHeight);
      activeUntil = performance.now() + 1600;
    };
    const onVisibility = () => {
      if (document.hidden) return;
      lastFrame = 0;
      if (!reducedMotion && !frame) frame = window.requestAnimationFrame(render);
    };
    let frame = 0;
    let lastFrame = 0;
    let time = 0;
    let disposed = false;
    const render = (now: number) => {
      frame = 0;
      if (disposed || document.hidden) return;
      if (!reducedMotion && now - lastFrame < 30) {
        frame = window.requestAnimationFrame(render);
        return;
      }
      const delta = lastFrame ? Math.min((now - lastFrame) / 1000, 0.05) : 0.016;
      lastFrame = now;
      if (!reducedMotion) time += delta;
      pointer.lerp(targetPointer, reducedMotion ? 0 : 0.065);
      const active = reducedMotion ? 0 : now < activeUntil ? 1 : 0;
      const pointerNdcX = pointer.x * 2 - 1;
      const pointerNdcY = pointer.y * 2 - 1;
      shared.uPointer.value.set(pointerNdcX, pointerNdcY);
      shared.uPointerActive.value += (active - shared.uPointerActive.value) * (reducedMotion ? 1 : 0.055);
      shared.uTime.value = time;
      const idleX = 0.5 + Math.sin(time * 0.19) * 0.17;
      const idleY = 0.53 + Math.cos(time * 0.16) * 0.12;
      const glowX = THREE.MathUtils.lerp(idleX, pointer.x, shared.uPointerActive.value);
      const glowY = THREE.MathUtils.lerp(idleY, pointer.y, shared.uPointerActive.value);
      fire.position.set((glowX * 2 - 1) * camera.right, glowY * 2 - 1, 0);
      renderer.render(scene, camera);
      if (!reducedMotion) frame = window.requestAnimationFrame(render);
    };

    window.addEventListener("resize", resize, { passive: true });
    window.addEventListener("pointermove", onPointerMove, { passive: true });
    document.addEventListener("visibilitychange", onVisibility);
    resize();
    frame = window.requestAnimationFrame(render);

    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", resize);
      window.removeEventListener("pointermove", onPointerMove);
      document.removeEventListener("visibilitychange", onVisibility);
      dotGeometry?.dispose();
      pointMaterial.dispose();
      fire.geometry.dispose();
      fire.material.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, []);

  return <div ref={hostRef} className="h-dotfield" aria-hidden="true" />;
}
