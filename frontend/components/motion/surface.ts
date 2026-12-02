"use client";
// transitions-dev modal orchestration for native <dialog>: open → showModal() then .is-open next frame;
// close → swap .is-open for .is-closing, close() after the close duration read from CSS (keeps JS in sync with :root).
import { useEffect, type RefObject } from "react";

const readMs = (name: string, fallback: number) => parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name)) || fallback;

export function useSurface(ref: RefObject<HTMLDialogElement | null>, open: boolean, closeVar = "--modal-close-dur") {
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open) {
      d.classList.remove("is-closing");
      if (!d.open) d.showModal();
      const raf = requestAnimationFrame(() => d.classList.add("is-open"));
      return () => cancelAnimationFrame(raf);
    }
    if (!d.open) return;
    d.classList.remove("is-open");
    d.classList.add("is-closing");
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const t = setTimeout(() => { d.close(); d.classList.remove("is-closing"); }, reduce ? 0 : readMs(closeVar, 150));
    return () => clearTimeout(t);
  }, [ref, open, closeVar]);
}
