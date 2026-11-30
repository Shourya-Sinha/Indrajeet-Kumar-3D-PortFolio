"use client";

import { useEffect, useRef } from "react";

interface Pointer {
  x: number;
  y: number;
  active: boolean;
}

/**
 * Lightweight 2D topographic field for the expertise panel.
 * Pointer proximity bends the flowing contour lines; no Three.js/WebGL
 * context is created. The drawing loop pauses when the section is off-screen.
 */
export function StackFieldCanvas() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const pointerRef = useRef<Pointer>({ x: 0, y: 0, active: false });

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d", { alpha: true });
    if (!canvas || !ctx) return;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let width = 0;
    let height = 0;
    let frame = 0;
    let time = 0;
    let visible = true;
    let pointerX = 0;
    let pointerY = 0;
    let pointerInfluence = 0;
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    const pointer = pointerRef.current;

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      width = Math.max(1, rect.width);
      height = Math.max(1, rect.height);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const draw = () => {
      frame = 0;
      if (!visible) return;
      time += reducedMotion ? 0 : 0.008;
      pointerInfluence += ((pointer.active ? 1 : 0) - pointerInfluence) * 0.075;
      pointerX += (pointer.x - pointerX) * 0.12;
      pointerY += (pointer.y - pointerY) * 0.12;

      ctx.clearRect(0, 0, width, height);
      const backdrop = ctx.createLinearGradient(0, 0, width, height);
      backdrop.addColorStop(0, "rgba(6, 18, 28, 0.98)");
      backdrop.addColorStop(0.52, "rgba(8, 12, 24, 0.96)");
      backdrop.addColorStop(1, "rgba(20, 12, 35, 0.98)");
      ctx.fillStyle = backdrop;
      ctx.fillRect(0, 0, width, height);

      const glow = ctx.createRadialGradient(
        pointerX || width * 0.54,
        pointerY || height * 0.46,
        0,
        pointerX || width * 0.54,
        pointerY || height * 0.46,
        Math.max(width, height) * 0.72
      );
      glow.addColorStop(0, `rgba(34, 211, 238, ${0.12 + pointerInfluence * 0.16})`);
      glow.addColorStop(0.42, "rgba(91, 87, 214, 0.08)");
      glow.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, width, height);

      const cols = Math.max(48, Math.floor(width / 8));
      const rows = Math.max(16, Math.floor(height / 15));
      const reach = Math.max(width, height) * 0.54;

      // Flowing horizontal contours, bent gently by cursor proximity.
      for (let row = 0; row <= rows; row++) {
        const baseY = (row / rows) * height;
        const phase = row * 0.48;
        const distanceY = baseY - pointerY;
        const influenceY = Math.exp(-(distanceY * distanceY) / (reach * reach));
        ctx.beginPath();

        for (let col = 0; col <= cols; col++) {
          const x = (col / cols) * width;
          const u = x / Math.max(width, 1);
          const distance = Math.hypot(x - pointerX, baseY - pointerY);
          const cursorWave = Math.sin(distance * 0.042 - time * 5.2) *
            Math.exp(-distance / Math.max(width * 0.4, 1)) *
            pointerInfluence * 15;
          const broadFlow =
            Math.sin(u * 7.2 + phase + time * 1.4) * 9 +
            Math.sin(u * 3.6 - phase * 0.7 - time * 0.72) * 8;
          const lift = Math.sin(u * Math.PI) * influenceY * pointerInfluence * 14;
          const y = baseY + broadFlow + cursorWave + lift;
          if (col === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }

        const active = pointerInfluence * influenceY;
        ctx.strokeStyle = row % 3 === 0
          ? `rgba(88, 220, 244, ${0.12 + active * 0.34})`
          : `rgba(137, 156, 221, ${0.075 + active * 0.18})`;
        ctx.lineWidth = row % 3 === 0 ? 1 : 0.7;
        ctx.stroke();
      }

      // Sparse luminous intersections add a quiet technical texture.
      for (let row = 2; row < rows; row += 4) {
        for (let col = 3; col < cols; col += 8) {
          const x = (col / cols) * width;
          const y = (row / rows) * height;
          const d = Math.hypot(x - pointerX, y - pointerY);
          const near = Math.max(0, 1 - d / (reach * 0.7)) * pointerInfluence;
          if (near < 0.015) continue;
          ctx.beginPath();
          ctx.arc(x, y, 0.8 + near * 1.6, 0, Math.PI * 2);
          ctx.fillStyle = `rgba(103, 232, 249, ${near * 0.75})`;
          ctx.fill();
        }
      }

      frame = window.requestAnimationFrame(draw);
    };

    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (visible && !frame) frame = window.requestAnimationFrame(draw);
      if (!visible && frame) {
        window.cancelAnimationFrame(frame);
        frame = 0;
      }
    }, { threshold: 0.05 });
    observer.observe(canvas);

    const resizeObserver = new ResizeObserver(resize);
    resizeObserver.observe(canvas);
    resize();
    frame = window.requestAnimationFrame(draw);

    return () => {
      observer.disconnect();
      resizeObserver.disconnect();
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, []);

  const updatePointer = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    pointerRef.current = {
      x: event.clientX - bounds.left,
      y: event.clientY - bounds.top,
      active: true,
    };
  };

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className="absolute inset-0 h-full w-full"
      onPointerMove={updatePointer}
      onPointerEnter={updatePointer}
      onPointerLeave={() => { pointerRef.current.active = false; }}
    />
  );
}
