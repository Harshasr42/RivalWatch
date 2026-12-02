"use client";
// transitions-dev modal orchestration for native <dialog>: open → showModal() then "is-open" next frame;
// close → "is-closing", close() after the close duration read from CSS (keeps JS in sync with :root).
// The phase lives in React state and is rendered into className. Adding classes imperatively is unsafe:
// any re-render that changes the dialog's className wipes them, leaving an open-but-invisible modal
// that makes the whole page inert.
import { useEffect, useState, type RefObject } from "react";

export type SurfacePhase = "" | "is-open" | "is-closing";

const readMs = (name: string, fallback: number) => parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name)) || fallback;

export function useSurface(ref: RefObject<HTMLDialogElement | null>, open: boolean, closeVar = "--modal-close-dur"): SurfacePhase {
  const [phase, setPhase] = useState<SurfacePhase>("");
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open) {
      if (!d.open) d.showModal();
      const raf = requestAnimationFrame(() => setPhase("is-open"));
      return () => cancelAnimationFrame(raf);
    }
    if (!d.open) return;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const raf = requestAnimationFrame(() => setPhase("is-closing"));
    const t = setTimeout(() => { d.close(); setPhase(""); }, reduce ? 0 : readMs(closeVar, 150));
    return () => { cancelAnimationFrame(raf); clearTimeout(t); };
  }, [ref, open, closeVar]);
  return phase;
}
