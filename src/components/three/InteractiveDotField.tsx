"use client";

import { useEffect, useRef } from "react";
import * as THREE from "three";

const FIREBALL_COUNT = 12;

const fireballVertex = `
  attribute float aAge;
  attribute float aSeed;
  uniform float uPixelRatio;
  uniform float uTime;
  varying float vLife;
  varying float vSeed;
  void main() {
    float age = aAge;
    float life = 1.0 - smoothstep(0.38, 0.72, age);
    float grow = smoothstep(0.0, 0.20, age);
    vec2 p = position.xy;
    p += vec2(sin(uTime * 7.0 + aSeed * 8.0), cos(uTime * 6.0 + aSeed * 4.0)) * 0.004 * life;
    gl_Position = vec4(p, 0.0, 1.0);
    gl_PointSize = mix(2.0, 13.0 + aSeed * 4.0, grow) * life * uPixelRatio;
    vLife = life;
    vSeed = aSeed;
  }
`;

const fireballFragment = `
  precision highp float;
  varying float vLife;
  varying float vSeed;
  void main() {
    vec2 p = gl_PointCoord - vec2(0.5);
    float radius = length(p) * 2.0;
    float core = 1.0 - smoothstep(0.0, 0.48, radius);
    float halo = exp(-radius * radius * 4.2) * 0.72;
    vec3 ember = vec3(1.0, 0.16 + vSeed * 0.15, 0.025);
    vec3 hotCore = vec3(1.0, 0.72 + vSeed * 0.18, 0.38);
    vec3 color = mix(ember, hotCore, smoothstep(0.18, 0.9, core));
    float alpha = (core * 0.68 + halo * 0.48) * vLife;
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
    gl_Position = vec4(p, 0.0, 1.0);
    gl_PointSize = aSize * uPixelRatio * (1.0 + influence * 0.8);
    vSeed = aSeed;
    vInfluence = influence;
    vTwinkle = 0.88 + 0.12 * sin(uTime * (0.7 + aSeed) + aPhase);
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
    vec3 dust = vec3(0.95, 0.89, 0.82);
    vec3 ember = vec3(1.0, 0.29, 0.08);
    vec3 color = mix(dust, ember, clamp(vInfluence * 1.1, 0.0, 1.0));
    float alpha = (0.42 + vSeed * 0.30) * vTwinkle;
    alpha *= max(core, halo * 0.32);
    alpha += vInfluence * halo * 0.42;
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
      const x = (column + 0.5) / columns;
      const y = (row + 0.5) / rows;
      positions[i * 3] = x * 2 - 1;
      positions[i * 3 + 1] = 1 - y * 2;
      positions[i * 3 + 2] = 0;
      sizes[i] = 1.35 + Math.random() * 1.15;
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
    const velocity = new THREE.Vector2();
    const targetVelocity = new THREE.Vector2();
    let pointerReady = false;
    let lastPointerAt = 0;
    let lastMoveAt = 0;
    let lastSpawnPosition: { x: number; y: number } | undefined;
    const emberTrail: { x: number; y: number; born: number }[] = [];
    const shared = {
      uPointer: { value: new THREE.Vector2(0, 0) },
      uPointerActive: { value: 0 },
      uTime: { value: 0 },
    };
    const fireballPositions = new Float32Array(FIREBALL_COUNT * 3);
    const fireballAges = new Float32Array(FIREBALL_COUNT).fill(2);
    const fireballGeometry = new THREE.BufferGeometry();
    const fireballPositionAttribute = new THREE.BufferAttribute(fireballPositions, 3);
    const fireballAgeAttribute = new THREE.BufferAttribute(fireballAges, 1);
    fireballGeometry.setAttribute("position", fireballPositionAttribute);
    fireballGeometry.setAttribute("aAge", fireballAgeAttribute);
    fireballGeometry.setAttribute("aSeed", new THREE.BufferAttribute(Float32Array.from({ length: FIREBALL_COUNT }, () => Math.random()), 1));
    const fireballUniforms = {
      uPixelRatio: { value: renderer.getPixelRatio() },
      uTime: shared.uTime,
    };
    const fireballMaterial = new THREE.ShaderMaterial({
      uniforms: fireballUniforms,
      vertexShader: fireballVertex,
      fragmentShader: fireballFragment,
      transparent: true,
      depthTest: false,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    const fireballs = new THREE.Points(fireballGeometry, fireballMaterial);
    fireballs.frustumCulled = false;
    fireballs.renderOrder = 2;
    scene.add(fireballs);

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

    const onPointerMove = (event: PointerEvent) => {
      if (reducedMotion) return;
      const nextX = event.clientX / window.innerWidth;
      const nextY = 1 - event.clientY / window.innerHeight;
      const now = performance.now();
      if (!pointerReady) {
        pointer.set(nextX, nextY);
        targetPointer.set(nextX, nextY);
        pointerReady = true;
        lastSpawnPosition = { x: nextX, y: nextY };
        emberTrail.push({ x: nextX, y: nextY, born: now });
        lastPointerAt = now;
        lastMoveAt = now;
        return;
      }
      const elapsed = Math.max((now - lastPointerAt) / 1000, 0.008);
      targetVelocity.set((nextX - targetPointer.x) / elapsed, (nextY - targetPointer.y) / elapsed);
      targetVelocity.clampLength(0, 3.5);
      targetPointer.set(nextX, nextY);
      lastPointerAt = now;
      lastMoveAt = now;

      if (lastSpawnPosition) {
        const dx = (nextX - lastSpawnPosition.x) * window.innerWidth;
        const dy = (nextY - lastSpawnPosition.y) * window.innerHeight;
        const distance = Math.hypot(dx, dy);
        if (distance >= 8) {
          const steps = Math.min(4, Math.max(1, Math.floor(distance / 12)));
          for (let step = 1; step <= steps; step += 1) {
            const t = step / steps;
            emberTrail.push({
              x: THREE.MathUtils.lerp(lastSpawnPosition.x, nextX, t),
              y: THREE.MathUtils.lerp(lastSpawnPosition.y, nextY, t),
              born: now - (steps - step) * 18,
            });
          }
          lastSpawnPosition = { x: nextX, y: nextY };
          if (emberTrail.length > FIREBALL_COUNT) emberTrail.splice(0, emberTrail.length - FIREBALL_COUNT);
        }
      }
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
      pointer.lerp(targetPointer, reducedMotion ? 0 : 0.16);
      velocity.lerp(targetVelocity, reducedMotion ? 0 : 0.26);
      targetVelocity.multiplyScalar(reducedMotion ? 0 : 0.78);
      const speed = velocity.length();
      const age = pointerReady ? Math.max(0, (now - lastMoveAt - 45) / 1000) : 10;
      const trail = pointerReady ? Math.min(1, speed * 1.15) * Math.exp(-age * 2.6) : 0;
      const easing = trail > shared.uPointerActive.value ? 0.24 : 0.11;
      shared.uPointerActive.value += (trail - shared.uPointerActive.value) * easing;
      shared.uTime.value = time;
      shared.uPointer.value.set(pointer.x * 2 - 1, pointer.y * 2 - 1);

      while (emberTrail.length && now - emberTrail[0].born > 720) emberTrail.shift();
      for (let i = 0; i < FIREBALL_COUNT; i += 1) {
        const particle = emberTrail[i];
        if (!particle) {
          fireballPositions[i * 3] = 3;
          fireballPositions[i * 3 + 1] = 3;
          fireballAges[i] = 2;
          continue;
        }
        fireballPositions[i * 3] = particle.x * 2 - 1;
        fireballPositions[i * 3 + 1] = 1 - particle.y * 2;
        fireballAges[i] = Math.max(0, (now - particle.born) / 1000);
      }
      fireballPositionAttribute.needsUpdate = true;
      fireballAgeAttribute.needsUpdate = true;
      renderer.render(scene, camera);
      if (!reducedMotion) frame = window.requestAnimationFrame(render);
    };
    const onVisibility = () => {
      if (document.hidden) return;
      lastFrame = 0;
      if (!reducedMotion && !frame) frame = window.requestAnimationFrame(render);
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
      fireballGeometry.dispose();
      fireballMaterial.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, []);

  return <div ref={hostRef} className="h-dotfield" aria-hidden="true" />;
}
