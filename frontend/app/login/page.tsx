import { Suspense } from "react";
import View from "./view";

export const metadata = { title: "Sign in" };

export default function Page() {
  return <Suspense><View /></Suspense>;
}
