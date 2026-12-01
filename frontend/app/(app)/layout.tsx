import { AppProvider } from "@/components/rw/app-context";
import { EvidenceProvider } from "@/components/rw/evidence";
import { AppShell } from "@/components/rw/shell";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <AppProvider>
      <EvidenceProvider>
        <AppShell>{children}</AppShell>
      </EvidenceProvider>
    </AppProvider>
  );
}
