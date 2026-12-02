"use client";
// Small, calm GSAP hooks for the app views. Transform/opacity only, scoped, auto-reverted, off under reduced motion.
import type { RefObject } from "react";
import { gsap, MQ, useGSAP } from "./gsap";

/** Items arrive: rise 10px + fade, 40ms stagger capped at 6 (DESIGN.md §6). Re-runs when `key` changes. */
export function useStaggerIn(scope: RefObject<HTMLElement | null>, selector: string, key: unknown) {
  useGSAP(() => {
    if (!scope.current) return; // list not mounted yet (loading/empty state)
    const mm = gsap.matchMedia();
    mm.add(MQ.motion, () => {
      const els = gsap.utils.toArray<HTMLElement>(selector, scope.current).slice(0, 6);
      if (els.length) gsap.from(els, { opacity: 0, y: 10, duration: 0.4, stagger: 0.04, ease: "power3.out", clearProps: "opacity,transform" });
    });
    return () => mm.revert();
  }, { scope, dependencies: [key], revertOnUpdate: true });
}

/** Chart entrance: bars grow from their baseline (scaleX), then stay put. */
export function useBarsIn(scope: RefObject<HTMLElement | null>, key: unknown) {
  useGSAP(() => {
    if (!scope.current) return;
    const mm = gsap.matchMedia();
    mm.add(MQ.motion, () => {
      gsap.from(gsap.utils.toArray<HTMLElement>(".rw-bar-fill", scope.current), { scaleX: 0, transformOrigin: "0% 50%", duration: 0.7, stagger: 0.04, ease: "power3.out" });
    });
    return () => mm.revert();
  }, { scope, dependencies: [key], revertOnUpdate: true });
}
