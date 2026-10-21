import { useEffect, useRef, useState } from "react";

interface ClickShockwave {
  id: number;
  x: number;
  y: number;
}

/**
 * CyberCursor - Premium futuristic cursor follower for Saba Center.
 *
 * Features:
 * - Fluid physics: Precision center dot + smooth trailing cyber ring with lerp inertia.
 * - Interactive awareness: Detects buttons, links, inputs, and interactive cards; ring expands
 *   into a glowing cyan/teal targeting aura.
 * - Punchy click feedback: Instant mousedown compression + radiating cyber shockwave.
 * - Zero interference: Pure pointer-events: none, transparent to all native OS and browser clicks.
 * - Clean fallbacks: Automatically disabled on touchscreens (pointer: coarse) and respects
 *   prefers-reduced-motion.
 */
export function CyberCursor() {
  const [enabled, setEnabled] = useState(false);
  const [isVisible, setIsVisible] = useState(false);
  const [isHovering, setIsHovering] = useState(false);
  const [isMouseDown, setIsMouseDown] = useState(false);
  const [shockwaves, setShockwaves] = useState<ClickShockwave[]>([]);

  const dotRef = useRef<HTMLDivElement>(null);
  const ringRef = useRef<HTMLDivElement>(null);

  // Positions
  const mousePos = useRef({ x: -100, y: -100 });
  const ringPos = useRef({ x: -100, y: -100 });
  const rafId = useRef<number | null>(null);
  const nextShockwaveId = useRef(0);

  useEffect(() => {
    // Only enable on fine pointer devices (desktop mouse/trackpad), not touchscreens
    if (typeof window === "undefined" || !window.matchMedia) return;
    const fineQuery = window.matchMedia("(pointer: fine)");
    setEnabled(fineQuery.matches);

    const onPointerMediaChange = (e: MediaQueryListEvent) => {
      setEnabled(e.matches);
    };
    fineQuery.addEventListener("change", onPointerMediaChange);

    return () => {
      fineQuery.removeEventListener("change", onPointerMediaChange);
    };
  }, []);

  useEffect(() => {
    if (!enabled) return;

    const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const lerpFactor = prefersReduced ? 1 : 0.22;

    const onMouseMove = (e: MouseEvent) => {
      mousePos.current.x = e.clientX;
      mousePos.current.y = e.clientY;
      if (!isVisible) setIsVisible(true);

      // Check if hovering over clickable or interactive element
      const target = e.target as HTMLElement | null;
      if (target) {
        const interactive = !!target.closest(
          "button, a, input, select, textarea, label, [role='button'], [role='link'], [role='checkbox'], [role='switch'], [role='tab'], .clickable, .press, [data-interactive]",
        );
        setIsHovering(interactive);
      }
    };

    const onMouseEnter = () => {
      setIsVisible(true);
    };

    const onMouseLeave = () => {
      setIsVisible(false);
    };

    const onMouseDown = (e: MouseEvent) => {
      setIsMouseDown(true);
      // Spawn subtle shockwave
      const id = ++nextShockwaveId.current;
      setShockwaves((prev) => [...prev.slice(-4), { id, x: e.clientX, y: e.clientY }]);
      setTimeout(() => {
        setShockwaves((prev) => prev.filter((sw) => sw.id !== id));
      }, 500);
    };

    const onMouseUp = () => {
      setIsMouseDown(false);
    };

    window.addEventListener("mousemove", onMouseMove, { passive: true });
    window.addEventListener("mouseenter", onMouseEnter, { passive: true });
    window.addEventListener("mouseleave", onMouseLeave, { passive: true });
    window.addEventListener("mousedown", onMouseDown, { passive: true });
    window.addEventListener("mouseup", onMouseUp, { passive: true });

    // Animation loop for smooth trailing ring physics
    const loop = () => {
      const mx = mousePos.current.x;
      const my = mousePos.current.y;

      if (ringPos.current.x === -100) {
        ringPos.current.x = mx;
        ringPos.current.y = my;
      } else {
        ringPos.current.x += (mx - ringPos.current.x) * lerpFactor;
        ringPos.current.y += (my - ringPos.current.y) * lerpFactor;
      }

      if (dotRef.current) {
        dotRef.current.style.transform = `translate3d(${mx}px, ${my}px, 0)`;
      }

      if (ringRef.current) {
        ringRef.current.style.transform = `translate3d(${ringPos.current.x}px, ${ringPos.current.y}px, 0)`;
      }

      rafId.current = requestAnimationFrame(loop);
    };

    rafId.current = requestAnimationFrame(loop);

    return () => {
      if (rafId.current) cancelAnimationFrame(rafId.current);
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseenter", onMouseEnter);
      window.removeEventListener("mouseleave", onMouseLeave);
      window.removeEventListener("mousedown", onMouseDown);
      window.removeEventListener("mouseup", onMouseUp);
    };
  }, [enabled, isVisible]);

  if (!enabled) return null;

  return (
    <div
      className={`fixed inset-0 pointer-events-none z-[999999] overflow-hidden transition-opacity duration-300 ${
        isVisible ? "opacity-100" : "opacity-0"
      }`}
      aria-hidden="true"
    >
      {/* Precision Inner Core Dot */}
      <div
        ref={dotRef}
        className="absolute top-0 left-0 -ml-[4px] -mt-[4px] w-[8px] h-[8px] rounded-full pointer-events-none transition-[width,height,background-color,box-shadow] duration-150"
        style={{
          backgroundColor: isHovering ? "#1de9b6" : "#00e5ff",
          boxShadow: isHovering
            ? "0 0 10px #1de9b6, 0 0 16px rgba(29, 233, 182, 0.7)"
            : "0 0 8px #00e5ff, 0 0 14px rgba(0, 229, 255, 0.6)",
          transform: "translate3d(-100px, -100px, 0)",
          transformOrigin: "center center",
        }}
      />

      {/* Trailing Cyber Aura Ring */}
      <div
        ref={ringRef}
        className={`absolute top-0 left-0 rounded-full pointer-events-none transition-[width,height,margin,border-color,background-color,box-shadow] duration-200 ease-out flex items-center justify-center ${
          isHovering
            ? "-ml-[24px] -mt-[24px] w-[48px] h-[48px] border-[1.5px] border-[#1de9b6] bg-[#00e5ff]/10 shadow-[0_0_20px_rgba(29,233,182,0.4)]"
            : isMouseDown
            ? "-ml-[14px] -mt-[14px] w-[28px] h-[28px] border border-[#00e5ff] bg-[#00e5ff]/20 shadow-[0_0_15px_rgba(0,229,255,0.5)]"
            : "-ml-[18px] -mt-[18px] w-[36px] h-[36px] border border-[#00e5ff]/45 bg-[#00e5ff]/[0.02] shadow-[0_0_10px_rgba(0,229,255,0.2)]"
        }`}
        style={{
          transform: "translate3d(-100px, -100px, 0)",
          transformOrigin: "center center",
        }}
      >
        {/* Subtle Cyber Reticle Marks on the Ring */}
        <div
          className={`absolute -top-1 left-1/2 -ml-[1px] w-[2px] h-[3px] bg-[#00e5ff]/60 rounded-full transition-opacity duration-200 ${
            isHovering ? "opacity-100 bg-[#1de9b6]" : "opacity-40"
          }`}
        />
        <div
          className={`absolute -bottom-1 left-1/2 -ml-[1px] w-[2px] h-[3px] bg-[#00e5ff]/60 rounded-full transition-opacity duration-200 ${
            isHovering ? "opacity-100 bg-[#1de9b6]" : "opacity-40"
          }`}
        />
        <div
          className={`absolute top-1/2 -left-1 -mt-[1px] h-[2px] w-[3px] bg-[#00e5ff]/60 rounded-full transition-opacity duration-200 ${
            isHovering ? "opacity-100 bg-[#1de9b6]" : "opacity-40"
          }`}
        />
        <div
          className={`absolute top-1/2 -right-1 -mt-[1px] h-[2px] w-[3px] bg-[#00e5ff]/60 rounded-full transition-opacity duration-200 ${
            isHovering ? "opacity-100 bg-[#1de9b6]" : "opacity-40"
          }`}
        />
      </div>

      {/* Radiating Click Shockwaves */}
      {shockwaves.map((sw) => (
        <div
          key={sw.id}
          className="absolute rounded-full border border-[#00e5ff] pointer-events-none animate-ping"
          style={{
            left: sw.x - 18,
            top: sw.y - 18,
            width: 36,
            height: 36,
            animationDuration: "450ms",
            animationIterationCount: 1,
            animationTimingFunction: "cubic-bezier(0, 0, 0.2, 1)",
          }}
        />
      ))}
    </div>
  );
}
