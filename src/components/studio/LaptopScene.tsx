"use client";

import React, { useEffect, useMemo, useRef } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { ContactShadows, Float, RoundedBox, Sparkles } from "@react-three/drei";
import * as THREE from "three";

/**
 * 3D Developer Workstation — built entirely from optimized primitives.
 *
 * A premium laptop displaying a code-editor interface (canvas texture),
 * flanked by floating dashboard / terminal panels, soft studio lighting,
 * sparse particles, and gentle mouse-parallax camera drift.
 * No external 3D models or HDR assets are loaded.
 */

/* ------------------------------------------------------------------ */
/* Canvas textures — drawn once, disposed on unmount                   */
/* ------------------------------------------------------------------ */

function makeCanvas(w: number, h: number) {
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d")!;
  return { canvas, ctx };
}

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

/** Code editor UI: title bar, sidebar, tabs, syntax-highlighted code, status bar. */
function createCodeEditorTexture(): THREE.CanvasTexture {
  const { canvas, ctx } = makeCanvas(1024, 640);
  const W = 1024;
  const H = 640;

  // Editor background
  ctx.fillStyle = "#0B0F16";
  ctx.fillRect(0, 0, W, H);

  // Title bar
  ctx.fillStyle = "#11161F";
  ctx.fillRect(0, 0, W, 44);
  const dots = ["#F87171", "#FBBF24", "#34D399"];
  dots.forEach((c, i) => {
    ctx.fillStyle = c;
    ctx.beginPath();
    ctx.arc(26 + i * 24, 22, 6, 0, Math.PI * 2);
    ctx.fill();
  });
  ctx.fillStyle = "#8B98AD";
  ctx.font = "500 15px 'JetBrains Mono', monospace";
  ctx.fillText("portfolio — studio.tsx", 110, 27);
  ctx.fillStyle = "#5B6B82";
  ctx.fillText("TypeScript · UTF-8", W - 190, 27);

  // Sidebar
  ctx.fillStyle = "#0E131C";
  ctx.fillRect(0, 44, 210, H - 44 - 30);
  ctx.font = "500 14px 'JetBrains Mono', monospace";
  const files: [string, string][] = [
    ["▾ src", "#E8EDF5"],
    ["  Hero.tsx", "#22D3EE"],
    ["  Projects.tsx", "#8B98AD"],
    ["  Services.tsx", "#8B98AD"],
    ["  Contact.tsx", "#8B98AD"],
    ["▾ components", "#E8EDF5"],
    ["  LaptopScene.tsx", "#A78BFA"],
    ["  Navbar.tsx", "#8B98AD"],
    ["▾ lib", "#E8EDF5"],
    ["  api.ts", "#8B98AD"],
  ];
  files.forEach(([label, color], i) => {
    ctx.fillStyle = color;
    ctx.fillText(label, 18, 78 + i * 26);
  });

  // Tabs
  ctx.fillStyle = "#11161F";
  ctx.fillRect(210, 44, W - 210, 38);
  ctx.fillStyle = "#0B0F16";
  ctx.fillRect(210, 44, 220, 38);
  ctx.fillStyle = "#22D3EE";
  ctx.fillRect(210, 80, 220, 2);
  ctx.fillStyle = "#E8EDF5";
  ctx.font = "500 14px 'JetBrains Mono', monospace";
  ctx.fillText("Hero.tsx", 226, 68);
  ctx.fillStyle = "#5B6B82";
  ctx.fillText("Projects.tsx", 452, 68);
  ctx.fillText("Services.tsx", 600, 68);

  // Code lines (token: [text, color])
  const code: [string, string][][] = [
    [["import ", "#C792EA"], ["{ Scene }", "#E8EDF5"], [" from ", "#C792EA"], ["\"./LaptopScene\"", "#A5D6A7"]],
    [["import ", "#C792EA"], ["{ motion }", "#E8EDF5"], [" from ", "#C792EA"], ["\"framer-motion\"", "#A5D6A7"]],
    [] as [string, string][],
    [["export default function ", "#82AAFF"], ["Hero", "#FFCB6B"], ["() {", "#E8EDF5"]],
    [["  return ", "#C792EA"], ["(", "#E8EDF5"]],
    [["    <", "#F07178"], ["section", "#FFCB6B"], [" className", "#82AAFF"], ["=", "#E8EDF5"], ["\"hero\"", "#A5D6A7"], [">", "#F07178"]],
    [["      <", "#F07178"], ["h1", "#FFCB6B"], [">Building Digital Experiences.", "#E8EDF5"], ["</", "#F07178"], ["h1", "#FFCB6B"], [">", "#F07178"]],
    [["      <", "#F07178"], ["LaptopScene", "#FFCB6B"], [" />", "#F07178"]],
    [["    </", "#F07178"], ["section", "#FFCB6B"], [">", "#F07178"]],
    [["  )", "#E8EDF5"]],
    [["}", "#E8EDF5"]],
  ];
  ctx.font = "500 16px 'JetBrains Mono', monospace";
  code.forEach((tokens, i) => {
    const y = 116 + i * 27;
    // line number
    ctx.fillStyle = "#3D4A5F";
    ctx.fillText(String(i + 1).padStart(2, " "), 226, y);
    let x = 268;
    for (const [text, color] of tokens) {
      ctx.fillStyle = color;
      ctx.fillText(text, x, y);
      x += ctx.measureText(text).width;
    }
  });

  // Cursor block
  ctx.fillStyle = "#22D3EE";
  ctx.fillRect(268 + ctx.measureText("      <LaptopScene />").width, 116 + 7 * 27 - 14, 9, 18);

  // Status bar
  ctx.fillStyle = "#0E3A4A";
  ctx.fillRect(0, H - 30, W, 30);
  ctx.fillStyle = "#A5F3FC";
  ctx.font = "500 13px 'JetBrains Mono', monospace";
  ctx.fillText("⎇ main", 16, H - 10);
  ctx.fillText("✓ 0 problems", 120, H - 10);
  ctx.fillText("Ln 9, Col 24", W - 220, H - 10);
  ctx.fillText("TypeScript React", W - 380, H - 10);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  return tex;
}

/** Dashboard panel: KPI cards + bar/line chart. */
function createDashboardTexture(): THREE.CanvasTexture {
  const { canvas, ctx } = makeCanvas(640, 420);
  const W = 640;
  const H = 420;
  ctx.fillStyle = "#0D1219";
  ctx.fillRect(0, 0, W, H);
  ctx.fillStyle = "#11161F";
  ctx.fillRect(0, 0, W, 46);
  ctx.fillStyle = "#E8EDF5";
  ctx.font = "600 17px 'Outfit', sans-serif";
  ctx.fillText("Analytics Overview", 22, 30);
  ctx.fillStyle = "#34D399";
  roundRect(ctx, W - 120, 12, 98, 24, 12);
  ctx.fill();
  ctx.fillStyle = "#06281C";
  ctx.font = "600 13px 'Outfit', sans-serif";
  ctx.fillText("● Live", W - 100, 29);

  // KPI cards
  const kpis: [string, string, string][] = [
    ["Performance", "98 / 100", "#22D3EE"],
    ["Uptime", "99.9%", "#34D399"],
    ["Deployments", "142", "#A78BFA"],
  ];
  kpis.forEach(([label, value, color], i) => {
    const x = 22 + i * 202;
    ctx.fillStyle = "#131A24";
    roundRect(ctx, x, 66, 184, 92, 14);
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.08)";
    ctx.stroke();
    ctx.fillStyle = "#8B98AD";
    ctx.font = "500 13px 'Outfit', sans-serif";
    ctx.fillText(label, x + 16, 92);
    ctx.fillStyle = color;
    ctx.font = "700 26px 'Outfit', sans-serif";
    ctx.fillText(value, x + 16, 130);
  });

  // Bar chart
  ctx.fillStyle = "#131A24";
  roundRect(ctx, 22, 178, W - 44, 220, 14);
  ctx.fill();
  ctx.strokeStyle = "rgba(255,255,255,0.08)";
  ctx.stroke();
  const bars = [0.42, 0.58, 0.5, 0.72, 0.64, 0.86, 0.78, 0.95, 0.88, 1.0, 0.92, 0.97];
  const chartX = 48;
  const chartW = W - 96;
  const chartH = 130;
  const baseY = 178 + 176;
  bars.forEach((v, i) => {
    const bw = chartW / bars.length;
    const bh = v * chartH;
    const grad = ctx.createLinearGradient(0, baseY - bh, 0, baseY);
    grad.addColorStop(0, i === bars.length - 1 ? "#22D3EE" : "#3B82F6");
    grad.addColorStop(1, "rgba(59,130,246,0.25)");
    ctx.fillStyle = grad;
    roundRect(ctx, chartX + i * bw + 5, baseY - bh, bw - 10, bh, 5);
    ctx.fill();
  });
  // Trend line
  ctx.strokeStyle = "#A78BFA";
  ctx.lineWidth = 3;
  ctx.beginPath();
  bars.forEach((v, i) => {
    const x = chartX + (i * chartW) / (bars.length - 1);
    const y = baseY - v * chartH - 8;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.lineWidth = 1;

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  return tex;
}

/** Terminal panel: build/deploy log lines. */
function createTerminalTexture(): THREE.CanvasTexture {
  const { canvas, ctx } = makeCanvas(640, 400);
  const W = 640;
  const H = 400;
  ctx.fillStyle = "#0A0E13";
  ctx.fillRect(0, 0, W, H);
  ctx.fillStyle = "#11161F";
  ctx.fillRect(0, 0, W, 42);
  ctx.fillStyle = "#E8EDF5";
  ctx.font = "600 15px 'JetBrains Mono', monospace";
  ctx.fillText("➜  production — zsh", 20, 27);

  const lines: [string, string][] = [
    ["$ npm run build", "#E8EDF5"],
    ["✓ Compiled successfully in 4.2s", "#34D399"],
    ["✓ Generating static pages (12/12)", "#34D399"],
    ["✓ Lighthouse Performance 98", "#22D3EE"],
    ["$ npm run deploy", "#E8EDF5"],
    ["→ Pushing to production…", "#8B98AD"],
    ["✓ Live at shourya.dev/studio", "#34D399"],
    ["✓ SSL verified · CDN cached", "#34D399"],
  ];
  ctx.font = "500 16px 'JetBrains Mono', monospace";
  lines.forEach(([text, color], i) => {
    ctx.fillStyle = color;
    ctx.fillText(text, 22, 78 + i * 36);
  });
  ctx.fillStyle = "#22D3EE";
  ctx.fillRect(22, 78 + lines.length * 36 - 14, 10, 18);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  return tex;
}

/** Keyboard deck texture (subtle key grid). */
function createKeyboardTexture(): THREE.CanvasTexture {
  const { canvas, ctx } = makeCanvas(1024, 360);
  ctx.fillStyle = "#12161D";
  ctx.fillRect(0, 0, 1024, 360);
  const cols = 15;
  const rows = 5;
  const padX = 36;
  const padY = 28;
  const gap = 10;
  const kw = (1024 - padX * 2 - gap * (cols - 1)) / cols;
  const kh = (360 - padY * 2 - gap * (rows - 1)) / rows;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const x = padX + c * (kw + gap);
      const y = padY + r * (kh + gap);
      const isSpace = r === rows - 1 && c >= 4 && c <= 10;
      if (isSpace) continue;
      ctx.fillStyle = r === 0 ? "#1A212C" : "#171D27";
      roundRect(ctx, x, y, kw, kh, 6);
      ctx.fill();
      ctx.strokeStyle = "rgba(255,255,255,0.05)";
      ctx.stroke();
    }
  }
  // Trackpad
  ctx.fillStyle = "#141A23";
  roundRect(ctx, 1024 / 2 - 150, 360 - 78, 300, 56, 10);
  ctx.fill();
  ctx.strokeStyle = "rgba(255,255,255,0.07)";
  ctx.stroke();

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  return tex;
}

/* ------------------------------------------------------------------ */
/* Scene pieces                                                        */
/* ------------------------------------------------------------------ */

function Laptop({ textures }: { textures: ReturnType<typeof useTextures> }) {
  const screenGroup = useRef<THREE.Group>(null);

  useEffect(() => {
    if (screenGroup.current) {
      screenGroup.current.rotation.x = -Math.PI / 2 + THREE.MathUtils.degToRad(18);
    }
  }, []);

  return (
    <group position={[0, -0.55, 0]}>
      {/* Base / keyboard deck */}
      <RoundedBox args={[3.6, 0.16, 2.4]} radius={0.06} smoothness={4} position={[0, 0, 0]}>
        <meshPhysicalMaterial color="#1B222D" metalness={0.75} roughness={0.32} clearcoat={0.6} clearcoatRoughness={0.25} />
      </RoundedBox>
      {/* Keyboard surface */}
      <mesh position={[0, 0.085, 0.12]} rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry args={[3.3, 1.55]} />
        <meshStandardMaterial map={textures.keyboard} roughness={0.55} metalness={0.35} />
      </mesh>

      {/* Hinge */}
      <mesh position={[0, 0.06, -1.18]}>
        <cylinderGeometry args={[0.07, 0.07, 3.3, 24]} />
        <meshStandardMaterial color="#2A3342" metalness={0.9} roughness={0.25} />
      </mesh>

      {/* Screen assembly */}
      <group ref={screenGroup} position={[0, 0.08, -1.18]}>
        <RoundedBox args={[3.6, 2.3, 0.09]} radius={0.05} smoothness={4} position={[0, 1.15, 0]}>
          <meshPhysicalMaterial color="#141A23" metalness={0.8} roughness={0.28} clearcoat={0.7} clearcoatRoughness={0.2} />
        </RoundedBox>
        {/* Display */}
        <mesh position={[0, 1.15, 0.048]}>
          <planeGeometry args={[3.38, 2.08]} />
          <meshBasicMaterial map={textures.code} toneMapped={false} />
        </mesh>
        {/* Screen glow spill */}
        <pointLight position={[0, 1.15, 0.7]} intensity={1.1} color="#7DD3FC" distance={4} />
      </group>
    </group>
  );
}

function FloatingPanel({
  texture,
  position,
  rotation,
  size,
  floatSpeed = 1.4,
}: {
  texture: THREE.Texture;
  position: [number, number, number];
  rotation: [number, number, number];
  size: [number, number];
  floatSpeed?: number;
}) {
  return (
    <Float speed={floatSpeed} rotationIntensity={0.12} floatIntensity={0.55}>
      <group position={position} rotation={rotation}>
        <RoundedBox args={[size[0] + 0.08, size[1] + 0.08, 0.05]} radius={0.04} smoothness={4}>
          <meshPhysicalMaterial color="#10151E" metalness={0.6} roughness={0.35} clearcoat={0.5} />
        </RoundedBox>
        <mesh position={[0, 0, 0.03]}>
          <planeGeometry args={size} />
          <meshBasicMaterial map={texture} toneMapped={false} transparent opacity={0.96} />
        </mesh>
      </group>
    </Float>
  );
}

function WorkstationRig({
  textures,
  compact,
  reducedMotion,
}: {
  textures: ReturnType<typeof useTextures>;
  compact: boolean;
  reducedMotion: boolean;
}) {
  const rig = useRef<THREE.Group>(null);

  useFrame((state, delta) => {
    const g = rig.current;
    if (!g) return;
    const t = state.clock.elapsedTime;
    const px = state.pointer.x;
    const py = state.pointer.y;
    const targetY = reducedMotion ? -0.32 : Math.sin(t * 0.12) * 0.14 + px * 0.28 - 0.32;
    const targetX = reducedMotion ? 0.06 : 0.06 + py * -0.08;
    g.rotation.y = THREE.MathUtils.damp(g.rotation.y, targetY, 2.2, delta);
    g.rotation.x = THREE.MathUtils.damp(g.rotation.x, targetX, 2.2, delta);
    if (!reducedMotion) {
      g.position.y = Math.sin(t * 0.55) * 0.05;
    }
  });

  return (
    <group ref={rig} rotation={[-0.02, -0.32, 0]}>
      {/* Studio lighting */}
      <ambientLight intensity={0.55} />
      <directionalLight position={[4, 6, 4]} intensity={1.6} color="#FFFFFF" castShadow />
      <pointLight position={[-4, 2.5, 3]} intensity={14} color="#22D3EE" distance={16} />
      <pointLight position={[4.5, -1, 2.5]} intensity={10} color="#8B5CF6" distance={15} />
      <pointLight position={[0, 3, -3]} intensity={6} color="#38BDF8" distance={14} />

      <Laptop textures={textures} />

      {/* Floating organized panels */}
      <FloatingPanel
        texture={textures.dashboard}
        position={[-2.55, 1.35, 0.35]}
        rotation={[0.08, 0.5, -0.04]}
        size={[1.7, 1.12]}
        floatSpeed={1.1}
      />
      <FloatingPanel
        texture={textures.terminal}
        position={[2.6, 0.95, 0.15]}
        rotation={[-0.05, -0.48, 0.03]}
        size={[1.55, 0.97]}
        floatSpeed={1.5}
      />
      {!compact && (
        <FloatingPanel
          texture={textures.dashboard}
          position={[1.9, 2.15, -0.9]}
          rotation={[0.12, -0.35, 0.05]}
          size={[1.15, 0.75]}
          floatSpeed={1.8}
        />
      )}

      {/* Sparse ambient particles */}
      <Sparkles count={compact ? 40 : 90} scale={[9, 5, 6]} size={2.2} speed={0.25} opacity={0.5} color="#7DD3FC" />
      <Sparkles count={compact ? 25 : 50} scale={[8, 4, 5]} size={1.6} speed={0.18} opacity={0.35} color="#C4B5FD" />

      {/* Ground shadow */}
      <ContactShadows position={[0, -1.28, 0]} opacity={0.55} scale={11} blur={2.6} far={3.2} resolution={512} color="#000000" />
    </group>
  );
}

function useTextures() {
  const textures = useMemo(
    () => ({
      code: createCodeEditorTexture(),
      dashboard: createDashboardTexture(),
      terminal: createTerminalTexture(),
      keyboard: createKeyboardTexture(),
    }),
    []
  );
  useEffect(() => {
    return () => {
      Object.values(textures).forEach((t) => t.dispose());
    };
  }, [textures]);
  return textures;
}

export function LaptopScene({ compact = false }: { compact?: boolean }) {
  const textures = useTextures();
  const [reducedMotion, setReducedMotion] = React.useState(false);

  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReducedMotion(mq.matches);
    const onChange = (e: MediaQueryListEvent) => setReducedMotion(e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  return (
    <Canvas
      dpr={[1, 1.75]}
      camera={{ position: [0, 0.6, 6.4], fov: 42 }}
      gl={{ antialias: true, alpha: true, powerPreference: "high-performance" }}
      aria-label="3D illustration of a developer workstation with a laptop showing a code editor"
      role="img"
    >
      <WorkstationRig textures={textures} compact={compact} reducedMotion={reducedMotion} />
    </Canvas>
  );
}
