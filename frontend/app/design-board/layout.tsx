import { notFound } from "next/navigation";

// Internal design board (tokens, signature components, OG card source): available in `next dev` only.
export default function DesignBoardLayout({ children }: { children: React.ReactNode }) {
  if (process.env.NODE_ENV === "production") notFound();
  return children;
}
