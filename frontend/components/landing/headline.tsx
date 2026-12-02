"use client";
// Hero text effect (React Bits DecryptedText): decrypts once on load, sequentially, ~1.2 s; static under reduced motion.
import DecryptedText from "@/components/react-bits/DecryptedText";

export function HeroHeadline({ text }: { text: string }) {
  return (
    <DecryptedText text={text} animateOn="view" sequential revealDirection="start" speed={28} maxIterations={8}
      characters="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789$%#+−Δ≈" encryptedClassName="text-signal" />
  );
}
