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
  uniform float uTrailStrength;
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

  void main() {
    vec2 uv = vUv;
    float t = uTime;
    float turbulence = noise21(vec2(uv.x * 9.0 - t * 2.8, uv.y * 5.0 + t * 0.7));
    float centerLine = 0.50 + sin(uv.x * 18.0 - t * 4.0) * 0.025 + (turbulence - 0.5) * 0.09;
    float distanceToFlame = abs(uv.y - centerLine);
    float tail = smoothstep(0.02, 0.22, uv.x) * (1.0 - smoothstep(0.78, 1.0, uv.x));
    float hotCore = exp(-distanceToFlame * distanceToFlame * 300.0) * tail;
    float emberBody = exp(-distanceToFlame * distanceToFlame * 78.0) * tail;
    float head = exp(-length((uv - vec2(0.76, 0.50)) * vec2(6.0, 10.0)) * 2.4);
    float sparks = smoothstep(0.55, 0.95, turbulence) * emberBody * 0.35;
    float heat = clamp(hotCore * 0.82 + emberBody * 0.42 + head * 0.48 + sparks, 0.0, 1.0);
    vec3 deepRed = vec3(0.42, 0.025, 0.008);
    vec3 flameRed = vec3(0.96, 0.12, 0.018);
    vec3 orange = vec3(1.0, 0.39, 0.08);
    vec3 whiteHot = vec3(1.0, 0.76, 0.42);
    vec3 color = mix(deepRed, flameRed, smoothstep(0.04, 0.42, heat));
    color = mix(color, orange, smoothstep(0.32, 0.75, heat));
    color = mix(color, whiteHot, smoothstep(0.72, 0.98, heat));
    float alpha = heat * uTrailStrength * (0.18 + hotCore * 0.34 + head * 0.16);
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
    let trailAngle = 0;
    const shared = {
      uPointer: { value: new THREE.Vector2(0, 0) },
      uPointerActive: { value: 0 },
      uTime: { value: 0 },
    };
    const fireUniforms = {
      uTrailStrength: { value: 0 },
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

    const onPointerMove = (event: PointerEvent) => {
      if (reducedMotion) return;
      const nextX = event.clientX / window.innerWidth;
      const nextY = 1 - event.clientY / window.innerHeight;
      const now = performance.now();
      if (!pointerReady) {
        pointer.set(nextX, nextY);
        targetPointer.set(nextX, nextY);
        pointerReady = true;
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
      fireUniforms.uTrailStrength.value = shared.uPointerActive.value;

      const worldVelocity = new THREE.Vector2(velocity.x * camera.right, velocity.y);
      if (worldVelocity.lengthSq() > 0.0008) trailAngle = Math.atan2(worldVelocity.y, worldVelocity.x);
      const direction = new THREE.Vector2(Math.cos(trailAngle), Math.sin(trailAngle));
      const cursorWorldX = (pointer.x * 2 - 1) * camera.right;
      const cursorWorldY = pointer.y * 2 - 1;
      // Place the hot leading tip at the cursor; the ember tail trails behind it.
      fire.position.set(cursorWorldX - direction.x * 0.57, cursorWorldY - direction.y * 0.57, 0);
      fire.rotation.z = trailAngle;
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
      fire.geometry.dispose();
      fire.material.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, []);

  return <div ref={hostRef} className="h-dotfield" aria-hidden="true" />;
}
