"use client";
// Landing choreography. All transform/opacity; scoped to the landing root; reverted on unmount (useGSAP);
// nothing runs under prefers-reduced-motion (content is fully visible without JS).
import type { RefObject } from "react";
import { gsap, MQ, ScrollTrigger, useGSAP } from "@/components/motion/gsap";

export function useLandingMotion(root: RefObject<HTMLDivElement | null>) {
  useGSAP(() => {
    const mm = gsap.matchMedia();

    // Nav ground once scrolled (works with or without motion).
    ScrollTrigger.create({
      start: 8, end: "max",
      onToggle: (self) => root.current?.querySelector(".rw-nav")?.toggleAttribute("data-scrolled", self.isActive),
    });

    mm.add(MQ.motion, () => {
      // 1. Hero intro: total ≤ 1.5 s (the headline itself decrypts via React Bits).
      const tl = gsap.timeline({ defaults: { ease: "power3.out", duration: 0.7 } });
      tl.from(".rw-hero-kicker", { opacity: 0, y: 8, duration: 0.5 }, 0)
        .from(".rw-hero-visual", { opacity: 0, scale: 0.92, duration: 0.9 }, 0.1)
        .from(".rw-hero-sub", { opacity: 0, y: 14 }, 0.45)
        .from(".rw-hero-cta > *", { opacity: 0, y: 12, stagger: 0.08, duration: 0.5 }, 0.6)
        .from(".rw-hero-clip", { opacity: 0, y: 24, duration: 0.6 }, 0.8); // ends at 1.4 s

      // 3. Architecture: packets flow layer to layer, each layer lights as a packet arrives; only while on screen.
      const flow = gsap.timeline({ repeat: -1, paused: true, defaults: { ease: "none" } });
      gsap.utils.toArray<HTMLElement>(".rw-arch-live .rw-flow-packet").forEach((p, i) => {
        flow.fromTo(p, { xPercent: 0, opacity: 0 }, { keyframes: [{ opacity: 1, duration: 0.15 }, { xPercent: 100, duration: 2.4 }, { opacity: 0, duration: 0.2 }] }, i * 0.9);
      });
      gsap.utils.toArray<HTMLElement>(".rw-arch-live .rw-layer-glow").forEach((g, i) => {
        flow.fromTo(g, { opacity: 0 }, { opacity: 1, duration: 0.25, yoyo: true, repeat: 1, ease: "power1.inOut" }, 0.2 + i * 0.75);
      });
      ScrollTrigger.create({ trigger: ".rw-arch-live", start: "top 85%", end: "bottom 15%", onToggle: (s) => (s.isActive ? flow.play() : flow.pause()) });

      // 4. Demo cards + principles arrive (once).
      ScrollTrigger.batch(".rw-demo-card", { once: true, start: "top 88%", onEnter: (els) => gsap.from(els, { opacity: 0, y: 18, stagger: 0.04, duration: 0.5 }) });
    });

    // 2. Pinned scroll story (desktop + motion): steps light up in turn, visuals cross-fade.
    mm.add(MQ.desktopMotion, () => {
      const section = root.current?.querySelector<HTMLElement>(".rw-story");
      section?.setAttribute("data-pinned", "");
      const steps = gsap.utils.toArray<HTMLElement>(".rw-story-step");
      const visuals = gsap.utils.toArray<HTMLElement>(".rw-story-visual");
      gsap.set(steps.slice(1), { opacity: 0.32 });
      gsap.set(visuals.slice(1), { opacity: 0, y: 24 });
      const tl = gsap.timeline({
        defaults: { duration: 1, ease: "power2.inOut" },
        scrollTrigger: { trigger: ".rw-story-pin", start: "top top", end: "+=200%", pin: true, scrub: 0.6, snap: { snapTo: [0, 0.5, 1], duration: 0.4, ease: "power1.inOut" } },
      });
      for (let i = 1; i < steps.length; i++) {
        tl.to(steps[i - 1], { opacity: 0.32 }, `s${i}`)
          .to(steps[i], { opacity: 1 }, `s${i}`)
          .to(visuals[i - 1], { opacity: 0, y: -24 }, `s${i}`)
          .to(visuals[i], { opacity: 1, y: 0 }, `s${i}`);
      }
      return () => section?.removeAttribute("data-pinned");
    });

    return () => mm.revert();
  }, { scope: root });
}
