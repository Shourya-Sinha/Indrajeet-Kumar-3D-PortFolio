"use client";

import { useEffect, useRef } from "react";

/**
 * The portfolio's single shared interaction canvas. It stays behind the
 * public page, and its signal field responds to pointer position and scroll
 * progress so every section feels like part of one continuous environment.
 */
export function GlobalInteractionCanvas() {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d", { alpha: false });
    if (!canvas || !ctx) return;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const pointer = { x: window.innerWidth * 0.5, y: window.innerHeight * 0.42, active: false };
    let pointerX = pointer.x;
    let pointerY = pointer.y;
    let pointerEnergy = 0;
    let width = 1;
    let height = 1;
    let scrollProgress = 0;
    let time = 0;
    let lastFrame = 0;
    let frame = 0;
    let disposed = false;
    const dpr = Math.min(window.devicePixelRatio || 1, 1.35);

    const resize = () => {
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      requestRender();
    };

    const updateScroll = () => {
      const range = Math.max(document.documentElement.scrollHeight - window.innerHeight, 1);
      scrollProgress = Math.min(1, Math.max(0, window.scrollY / range));
      requestRender();
    };

    const onPointerMove = (event: PointerEvent) => {
      pointer.x = event.clientX;
      pointer.y = event.clientY;
      pointer.active = true;
      requestRender();
    };
    const onPointerOut = (event: PointerEvent) => {
      if (!event.relatedTarget) {
        pointer.active = false;
        requestRender();
      }
    };
    const onVisibility = () => {
      if (document.hidden) {
        cancelAnimationFrame(frame);
        frame = 0;
      } else requestRender();
    };

    const render = (now: number) => {
      frame = 0;
      if (disposed || document.hidden) return;
      if (now - lastFrame < 30) {
        requestRender();
        return;
      }
      lastFrame = now;
      if (!reducedMotion) time += 0.009;
      pointerX += (pointer.x - pointerX) * 0.09;
      pointerY += (pointer.y - pointerY) * 0.09;
      pointerEnergy += ((pointer.active ? 1 : 0) - pointerEnergy) * 0.045;

      // Deep, quiet base with a scroll-shifting cool-to-violet ambient bloom.
      const base = ctx.createLinearGradient(0, 0, width, height);
      base.addColorStop(0, "#05080d");
      base.addColorStop(0.52, "#070b13");
      base.addColorStop(1, "#090812");
      ctx.fillStyle = base;
      ctx.fillRect(0, 0, width, height);

      const glowX = pointerEnergy > 0.015 ? pointerX : width * (0.25 + scrollProgress * 0.5);
      const glowY = pointerEnergy > 0.015 ? pointerY : height * 0.42;
      const radius = Math.max(width, height) * (0.52 + pointerEnergy * 0.16);
      const glow = ctx.createRadialGradient(glowX, glowY, 0, glowX, glowY, radius);
      const cyan = 0.07 + pointerEnergy * 0.12;
      const violet = 0.035 + scrollProgress * 0.035;
      glow.addColorStop(0, `rgba(22, 130, 158, ${cyan})`);
      glow.addColorStop(0.45, `rgba(65, 73, 142, ${violet})`);
      glow.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, width, height);

      // Contour field: a single procedural surface shared by every section.
      const lines = Math.max(28, Math.min(48, Math.floor(height / 17)));
      const segments = Math.max(64, Math.min(120, Math.floor(width / 12)));
      const influenceRadius = Math.max(width, height) * 0.32;
      for (let row = 0; row <= lines; row++) {
        const y0 = (row / lines) * height;
        const phase = row * 0.31 + scrollProgress * 2.4;
        ctx.beginPath();
        for (let col = 0; col <= segments; col++) {
          const x = (col / segments) * width;
          const u = x / width;
          const dX = x - pointerX;
          const dY = y0 - pointerY;
          const dist = Math.hypot(dX, dY);
          const falloff = Math.exp(-(dist * dist) / (influenceRadius * influenceRadius));
          const ripple = Math.sin(dist * 0.052 - time * 4.4) * falloff * pointerEnergy * 24;
          const flowing =
            Math.sin(u * 7.1 + phase + time * 0.72) * (8 + scrollProgress * 5) +
            Math.sin(u * 3.2 - phase * 0.62 - time * 0.48) * 11;
          const cursorLift = Math.cos(u * Math.PI * 2 + phase) * falloff * pointerEnergy * 8;
          const y = y0 + flowing + ripple + cursorLift;
          if (col === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        const activeLine = row % 4 === 0;
        ctx.strokeStyle = activeLine
          ? `rgba(91, 206, 221, ${0.08 + pointerEnergy * 0.16})`
          : `rgba(142, 155, 197, ${0.035 + pointerEnergy * 0.055})`;
        ctx.lineWidth = activeLine ? 1 : 0.65;
        ctx.stroke();
      }

      if (!reducedMotion || pointerEnergy > 0.02) requestRender();
    };

    const requestRender = () => {
      if (!frame && !disposed && !document.hidden) frame = window.requestAnimationFrame(render);
    };

    window.addEventListener("resize", resize, { passive: true });
    window.addEventListener("scroll", updateScroll, { passive: true });
    window.addEventListener("pointermove", onPointerMove, { passive: true });
    window.addEventListener("pointerout", onPointerOut, { passive: true });
    document.addEventListener("visibilitychange", onVisibility);
    resize();
    updateScroll();
    requestRender();

    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", resize);
      window.removeEventListener("scroll", updateScroll);
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerout", onPointerOut);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 h-screen w-screen"
    />
  );
}
