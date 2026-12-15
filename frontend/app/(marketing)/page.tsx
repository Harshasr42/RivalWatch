import { HeroHeadline } from "@/components/landing/headline";
import { Landing } from "@/components/landing/landing";
import { LenisScroll } from "@/components/motion/lenis";

const HEADLINE = "Every competitor move, with the evidence.";

export default function Home() {
  return (
    <>
      <LenisScroll />
      <Landing label={HEADLINE} headline={<HeroHeadline text={HEADLINE} />} />
    </>
  );
}
