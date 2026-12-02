import { HeroHeadline } from "@/components/landing/headline";
import { Landing } from "@/components/landing/landing";
import { LenisScroll } from "@/components/motion/lenis";

export default function Home() {
  return (
    <>
      <LenisScroll />
      <Landing headline={<HeroHeadline text="Every competitor move, with the evidence." />} />
    </>
  );
}
