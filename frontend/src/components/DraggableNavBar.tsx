import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import type { NavRoute } from '../types';

export interface PrimaryNavItem {
  id: NavRoute;
  label: string;
  matchRoutes?: NavRoute[];
}

export function DraggableNavBar({
  items,
  activeRoute,
  onSelect,
  size = 'md',
  className = 'hidden lg:flex',
}: {
  items: PrimaryNavItem[];
  activeRoute: NavRoute;
  onSelect: (id: NavRoute) => void;
  size?: 'md' | 'sm';
  className?: string;
}) {
  const navRef = useRef<HTMLElement | null>(null);
  const btnRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const activeIndex = items.findIndex((item) =>
    item.matchRoutes ? item.matchRoutes.includes(activeRoute) : item.id === activeRoute,
  );

  const [pillRect, setPillRect] = useState<{ x: number; width: number }>({ x: 4, width: 0 });
  const [dragging, setDragging] = useState(false);
  const [dragX, setDragX] = useState(0);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const dragState = useRef<{
    active: boolean;
    hasMoved: boolean;
    startClientX: number;
    startPillX: number;
    pillWidth: number;
    navWidth: number;
    latestIdx: number;
  }>({
    active: false,
    hasMoved: false,
    startClientX: 0,
    startPillX: 0,
    pillWidth: 0,
    navWidth: 0,
    latestIdx: 0,
  });

  const measureActive = useCallback(() => {
    if (activeIndex < 0) {
      setPillRect((prev) => ({ ...prev, width: 0 }));
      return;
    }
    const btn = btnRefs.current[activeIndex];
    if (btn) {
      setPillRect({ x: btn.offsetLeft, width: btn.offsetWidth });
    }
  }, [activeIndex]);

  useLayoutEffect(() => {
    if (!dragging) measureActive();
  }, [activeIndex, dragging, measureActive, items.length]);

  useEffect(() => {
    window.addEventListener('resize', measureActive);
    return () => window.removeEventListener('resize', measureActive);
  }, [measureActive]);

  const findNearestIndex = useCallback(
    (pillCenterX: number): number => {
      let bestIdx = 0;
      let bestDist = Infinity;
      items.forEach((_, idx) => {
        const btn = btnRefs.current[idx];
        if (!btn) return;
        const center = btn.offsetLeft + btn.offsetWidth / 2;
        const dist = Math.abs(pillCenterX - center);
        if (dist < bestDist) {
          bestDist = dist;
          bestIdx = idx;
        }
      });
      return bestIdx;
    },
    [items],
  );

  useEffect(() => {
    const onPointerMove = (e: PointerEvent) => {
      const ds = dragState.current;
      if (!ds.active) return;

      const dx = e.clientX - ds.startClientX;
      if (!ds.hasMoved && Math.abs(dx) > 4) {
        ds.hasMoved = true;
        setDragging(true);
      }
      if (!ds.hasMoved) return;

      const maxX = Math.max(4, ds.navWidth - ds.pillWidth - 4);
      const clampedX = Math.min(maxX, Math.max(4, ds.startPillX + dx));
      const nearest = findNearestIndex(clampedX + ds.pillWidth / 2);

      ds.latestIdx = nearest;
      setDragX(clampedX);
      setHoverIdx(nearest);
    };

    const onPointerUp = () => {
      const ds = dragState.current;
      if (!ds.active) return;
      ds.active = false;

      if (ds.hasMoved) {
        const targetItem = items[ds.latestIdx];
        setDragging(false);
        setHoverIdx(null);
        if (targetItem) onSelect(targetItem.id);
        // Reset after the browser's click event fires so future clicks work normally
        setTimeout(() => {
          dragState.current.hasMoved = false;
        }, 0);
      } else {
        ds.hasMoved = false;
      }
    };

    window.addEventListener('pointermove', onPointerMove);
    window.addEventListener('pointerup', onPointerUp);
    return () => {
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerUp);
    };
  }, [findNearestIndex, items, onSelect]);

  const handlePillPointerDown = (e: React.PointerEvent, idx: number) => {
    if (idx !== activeIndex || !navRef.current) return;
    const btn = btnRefs.current[idx];
    if (!btn) return;

    dragState.current = {
      active: true,
      hasMoved: false,
      startClientX: e.clientX,
      startPillX: btn.offsetLeft,
      pillWidth: btn.offsetWidth,
      navWidth: navRef.current.offsetWidth,
      latestIdx: idx,
    };
    setDragX(btn.offsetLeft);
    setHoverIdx(idx);
  };

  const displayIdx = dragging && hoverIdx !== null ? hoverIdx : activeIndex;
  const targetWidth =
    dragging && hoverIdx !== null && btnRefs.current[hoverIdx]
      ? btnRefs.current[hoverIdx]!.offsetWidth
      : pillRect.width;
  const targetX = dragging ? dragX : pillRect.x;

  const isCompact = size === 'sm';

  return (
    <nav
      ref={navRef}
      aria-label={isCompact ? 'Section navigation' : 'Primary navigation'}
      className={`relative items-center gap-1 bg-[var(--bg-subtle)] p-1 rounded-full border border-[var(--border)] select-none ${className}`}
    >
      {targetWidth > 0 && (
        <motion.div
          aria-hidden="true"
          initial={false}
          animate={{ x: targetX, width: targetWidth }}
          transition={
            dragging
              ? { type: 'tween', duration: 0.04 }
              : { type: 'spring', stiffness: 460, damping: 34 }
          }
          className={`absolute left-0 top-1 bottom-1 rounded-full bg-[var(--accent)] shadow-sm pointer-events-none ${
            dragging ? 'scale-[1.03]' : ''
          }`}
        />
      )}

      {items.map((item, idx) => {
        const isHighlighted = idx === displayIdx;
        return (
          <button
            key={item.id}
            ref={(el) => {
              btnRefs.current[idx] = el;
            }}
            type="button"
            onPointerDown={(e) => handlePillPointerDown(e, idx)}
            onClick={() => {
              if (!dragState.current.hasMoved) onSelect(item.id);
            }}
            className={`relative z-10 rounded-full font-medium whitespace-nowrap transition-colors duration-150 ${
              isCompact ? 'px-3 py-1 text-xs' : 'px-3.5 py-1.5 text-[13px]'
            } ${
              idx === activeIndex ? 'cursor-grab active:cursor-grabbing' : 'cursor-pointer'
            } ${
              isHighlighted
                ? 'text-[var(--accent-ink)]'
                : 'text-[var(--text-secondary)] hover:text-[var(--text)]'
            }`}
          >
            {item.label}
          </button>
        );
      })}
    </nav>
  );
}
