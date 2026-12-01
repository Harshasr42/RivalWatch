import { Suspense } from "react";
import { LoadingBlock } from "@/components/rw/ui";
import View from "./view";

export const metadata = { title: "Battlecards" };

export default function Page() {
  return <Suspense fallback={<LoadingBlock rows={6} />}><View /></Suspense>;
}
