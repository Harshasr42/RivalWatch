"use client";
import { useSearchParams } from "next/navigation";
import { Button } from "@/components/ui/button";
import { inputCls } from "@/components/rw/ui";

export default function View() {
  const params = useSearchParams();
  const failed = params.get("error") === "1";
  return (
    <main className="grid min-h-dvh place-items-center bg-ground px-4 text-ink">
      <form method="post" action="/rw-auth" className="w-full max-w-sm space-y-4 rounded-lg border border-line-strong bg-surface p-6">
        <h1 className="font-display text-xl">RivalWatch</h1>
        <p className="text-sm text-ink-muted">This workspace is protected by a shared passcode.</p>
        <input type="hidden" name="next" value={params.get("next") ?? "/"} />
        <label htmlFor="passcode" className="block text-sm font-medium">Passcode</label>
        <input id="passcode" name="passcode" type="password" autoComplete="current-password" required autoFocus
          className={inputCls} aria-invalid={failed || undefined} aria-describedby={failed ? "passcode-error" : undefined} />
        {failed ? <p id="passcode-error" role="alert" className="text-sm text-removed">That passcode is not correct.</p> : null}
        <Button type="submit" className="w-full">Continue</Button>
      </form>
    </main>
  );
}
