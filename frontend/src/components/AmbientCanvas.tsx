import { useEffect, useRef } from 'react';

interface AmbientCanvasProps {
  dark: boolean;
  density?: number;
  className?: string;
}

/**
 * Lightweight neural point-field inspired by The BrAIn (AQuest) & False Saint.
 * Honors prefers-reduced-motion and pauses automatically when hidden.
 */
export function AmbientCanvas({ dark, density = 42, className = '' }: AmbientCanvasProps) {
  const ref = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let raf = 0;
    let w = 0;
    let h = 0;
    let mx = -9999;
    let my = -9999;

    const particles = Array.from({ length: density }, () => ({
      x: Math.random(),
      y: Math.random(),
      vx: (Math.random() - 0.5) * 0.00035,
      vy: (Math.random() - 0.5) * 0.00035,
      r: Math.random() * 1.6 + 0.6,
    }));

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = canvas.clientWidth;
      h = canvas.clientHeight;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();

    const onMove = (e: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      mx = e.clientX - rect.left;
      my = e.clientY - rect.top;
    };
    const onLeave = () => {
      mx = -9999;
      my = -9999;
    };
    window.addEventListener('resize', resize);
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerleave', onLeave);

    const draw = () => {
      if (!document.hidden) {
        ctx.clearRect(0, 0, w, h);
        const dotColor = dark ? 'rgba(129,140,248,0.55)' : 'rgba(14,17,22,0.22)';
        const lineRgb = dark ? '56,189,248' : '2,132,199';

        for (let i = 0; i < particles.length; i++) {
          const p = particles[i];
          p.x += p.vx;
          p.y += p.vy;
          if (p.x < 0 || p.x > 1) p.vx *= -1;
          if (p.y < 0 || p.y > 1) p.vy *= -1;
          const px = p.x * w;
          const py = p.y * h;

          // Subtle cursor attraction
          const dxm = mx - px;
          const dym = my - py;
          const dm = Math.hypot(dxm, dym);
          const ox = dm < 140 ? (dxm / 140) * 6 : 0;
          const oy = dm < 140 ? (dym / 140) * 6 : 0;

          ctx.fillStyle = dotColor;
          ctx.beginPath();
          ctx.arc(px + ox, py + oy, p.r, 0, Math.PI * 2);
          ctx.fill();

          for (let j = i + 1; j < particles.length; j++) {
            const q = particles[j];
            const qx = q.x * w;
            const qy = q.y * h;
            const dist = Math.hypot(px - qx, py - qy);
            if (dist < 135) {
              const alpha = (1 - dist / 135) * (dark ? 0.16 : 0.09);
              ctx.strokeStyle = `rgba(${lineRgb},${alpha.toFixed(3)})`;
              ctx.lineWidth = 0.8;
              ctx.beginPath();
              ctx.moveTo(px + ox, py + oy);
              ctx.lineTo(qx, qy);
              ctx.stroke();
            }
          }
        }
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('resize', resize);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerleave', onLeave);
    };
  }, [dark, density]);

  return <canvas ref={ref} aria-hidden="true" className={`pointer-events-none block h-full w-full ${className}`} />;
}
