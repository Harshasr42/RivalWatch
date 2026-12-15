"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { CircleHelp, Menu, MessageSquareText, Search } from "lucide-react";
import { cn } from "@/lib/utils";
import { useApp } from "./app-context";
import { CommandPalette } from "./command-palette";
import { Logo } from "./logo";
import { GuideDrawer } from "./onboarding";
import { GROUPS, NAV } from "./nav";
import { Radar } from "./signals";
import { ThemeToggle } from "./theme-toggle";
import { Dialog, Kbd } from "./ui";

function isTyping(e: KeyboardEvent) {
  const t = e.target as HTMLElement | null;
  return !!t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName));
}

export function WorkspaceSwitch({ compact }: { compact?: boolean }) {
  const { workspace, switchWorkspace } = useApp();
  if (!workspace) return null;
  const demo = workspace.active === "demo";
  return (
    <div role="radiogroup" aria-label="Workspace" className="inline-flex h-8 items-center rounded-md border border-line-strong p-0.5 text-xs">
      {(["real", "demo"] as const).map((w) => (
        <button key={w} role="radio" aria-checked={workspace.active === w} type="button"
          disabled={w === "demo" && !workspace.demo_available}
          title={w === "demo" && !workspace.demo_available ? "Build it: backend\\.venv\\Scripts\\python -m rivalwatch.demo.seed" : undefined}
          onClick={() => workspace.active !== w && switchWorkspace(w)}
          className={cn("h-full whitespace-nowrap rounded-[3px] px-2.5 font-mono uppercase tracking-[0.06em] transition-colors duration-[var(--duration-quick)] disabled:opacity-40",
            workspace.active === w ? (w === "demo" ? "bg-evidence text-signal-ink" : "bg-signal text-signal-ink") : "text-ink-muted hover:text-ink")}>
          {w === "demo" ? "sandbox" : "live"}{!compact && w === "demo" && demo ? " · offline" : ""}
        </button>
      ))}
    </div>
  );
}

/** usePathname needs a Suspense boundary on dynamic routes (cacheComponents); the fallback is the same list, unhighlighted. */
function NavList(props: { onNavigate?: () => void }) {
  return <Suspense fallback={<NavLinks {...props} path="" />}><NavWithPath {...props} /></Suspense>;
}

function NavWithPath(props: { onNavigate?: () => void }) {
  return <NavLinks {...props} path={usePathname()} />;
}

function NavLinks({ onNavigate, path }: { onNavigate?: () => void; path: string }) {
  const { unreadCount } = useApp();
  return (
    <nav aria-label="Main" className="flex flex-col gap-5">
      {GROUPS.map((g) => (
        <div key={g}>
          <p className="label-code mb-1.5 px-2.5">{g}</p>
          <ul className="space-y-px">
            {NAV.filter((n) => n.group === g).map((n) => {
              const active = path === n.href || path.startsWith(n.href + "/");
              const Icon = n.icon;
              return (
                <li key={n.href}>
                  <Link href={n.href} onClick={onNavigate} aria-current={active ? "page" : undefined}
                    className={cn("group flex h-8 items-center gap-2.5 rounded-md px-2.5 text-sm transition-colors duration-[var(--duration-quick)]",
                      active ? "bg-raised text-ink" : cn("hover:bg-raised/60 hover:text-ink", n.secondary ? "text-ink-faint" : "text-ink-muted"))}>
                    <Icon className={cn("size-4 shrink-0", active ? "text-signal" : "text-ink-faint group-hover:text-ink-muted")} aria-hidden />
                    <span className="truncate">{n.label}</span>
                    {n.href === "/alerts" && unreadCount ? <span className="ml-auto font-mono text-2xs text-evidence tnum">{unreadCount > 99 ? "99+" : unreadCount}</span> : null}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

/** Radar in the top bar: pings (amber) on alert arrival; the unread badge slides in (transitions-dev badge). Click → alerts. */
function TopRadar() {
  const { pingAt, unread, unreadCount } = useApp();
  const [hot, setHot] = useState(false);
  const badge = useRef<HTMLSpanElement>(null);
  const prev = useRef(pingAt);
  useEffect(() => {
    if (pingAt === prev.current) return;
    prev.current = pingAt;
    const b = badge.current;
    if (b) { b.dataset.open = "false"; void b.offsetWidth; b.dataset.open = "true"; } // replay the slide-in
    const on = setTimeout(() => setHot(true), 0);
    const off = setTimeout(() => setHot(false), 6000);
    return () => { clearTimeout(on); clearTimeout(off); };
  }, [pingAt]);
  return (
    <Link href="/alerts" aria-label={`Alerts: ${unreadCount} unread`} className="rw-press relative flex items-center rounded-md px-1.5 py-1 hover:bg-raised">
      <span className="relative">
        <Radar size={28} pings={unread.slice(0, 4).map((a, i) => ({ a: (a.id * 137) % 360, r: 0.45 + (i % 3) * 0.18, hot: hot && i === 0 }))} />
        <span ref={badge} className="t-badge" data-open={unreadCount ? "true" : "false"} aria-hidden>
          <span className="t-badge-dot min-w-4 rounded-full bg-evidence px-1 text-center font-mono text-[10px] leading-4 text-signal-ink tnum">{unreadCount > 99 ? "99+" : unreadCount}</span>
        </span>
      </span>
    </Link>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { workspace, apiError, openGuide } = useApp();
  const [palette, setPalette] = useState(false);
  const [menu, setMenu] = useState(false);
  const chord = useRef<number>(0);
  const closePalette = useCallback(() => setPalette(false), []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((p) => !p); return; }
      if (isTyping(e) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "?") { e.preventDefault(); openGuide("shortcuts"); return; }
      if (e.key === "g") { chord.current = Date.now(); return; }
      if (Date.now() - chord.current < 900) {
        const n = NAV.find((x) => x.key === e.key);
        chord.current = 0;
        if (n) { e.preventDefault(); router.push(n.href); }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [router, openGuide]);

  return (
    <div className="flex min-h-dvh">
      <a href="#main" className="sr-only rounded-md bg-signal px-3 py-2 text-sm font-medium text-signal-ink focus-visible:not-sr-only focus-visible:fixed focus-visible:left-3 focus-visible:top-3 focus-visible:z-[70]">Skip to content</a>
      <aside className="sticky top-0 hidden h-dvh w-60 shrink-0 flex-col border-r border-line bg-ground lg:flex">
        <div className="flex h-14 items-center px-4"><Link href="/" aria-label="RivalWatch home"><Logo className="h-6" /></Link></div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 py-3"><NavList /></div>
        <div className="border-t border-line p-3 text-2xs text-ink-faint">
          <p className="font-mono">{workspace?.active === "demo" ? "SANDBOX · sample data, offline" : "LIVE · public pages only"}</p>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-40 flex h-14 items-center gap-2 border-b border-line bg-ground/90 px-3 backdrop-blur-[6px] sm:gap-3 sm:px-5">
          <button type="button" onClick={() => setMenu(true)} aria-label="Open menu" aria-expanded={menu} className="rw-press inline-flex size-9 items-center justify-center rounded-md text-ink-muted hover:bg-raised lg:hidden"><Menu className="size-5" /></button>
          <Link href="/" className="hidden sm:block lg:hidden" aria-label="RivalWatch home"><Logo className="h-5" /></Link>
          <button type="button" onClick={() => setPalette(true)}
            className="ml-auto flex h-9 min-w-0 items-center gap-2 rounded-md border border-line-strong px-3 text-sm text-ink-muted transition-colors hover:border-ink-faint hover:text-ink sm:ml-0 sm:w-72">
            <Search className="size-4 shrink-0" aria-hidden />
            <span className="hidden truncate sm:inline">Search or ask anything</span>
            <span className="ml-auto hidden gap-1 sm:flex"><Kbd>Ctrl</Kbd><Kbd>K</Kbd></span>
            <span className="sr-only sm:hidden">Open command palette</span>
          </button>
          <div className="flex shrink-0 items-center gap-2 whitespace-nowrap sm:ml-auto">
            <Link href="/ask" title="Ask RivalWatch (g a)"
              className="rw-press inline-flex h-8 items-center gap-1.5 rounded-md border border-line-strong px-2 text-xs text-ink-muted transition-colors hover:border-ink-faint hover:text-ink">
              <MessageSquareText className="size-4" aria-hidden /><span className="hidden font-mono uppercase tracking-[0.06em] md:inline">Ask</span><span className="sr-only md:hidden">Ask RivalWatch</span>
            </Link>
            <div className="hidden sm:flex"><WorkspaceSwitch /></div>
            <button type="button" onClick={() => openGuide()} aria-label="Open guide" title="Guide (?)"
              className="rw-press inline-flex h-8 items-center gap-1.5 rounded-md border border-line-strong px-2 text-xs text-ink-muted transition-colors hover:border-ink-faint hover:text-ink">
              <CircleHelp className="size-4" aria-hidden /><span className="hidden font-mono uppercase tracking-[0.06em] sm:inline">Guide</span>
            </button>
          </div>
          <TopRadar />
          <ThemeToggle />
        </header>

        {workspace?.active === "demo" ? (
          <div className="border-b border-evidence/30 bg-evidence/10 px-5 py-1.5 text-xs text-ink">
            <span className="font-mono uppercase tracking-[0.06em] text-evidence">Sandbox workspace</span> · Sample SaaS data, offline. Collection and discovery are off. Switch to Live to watch live sites.
          </div>
        ) : null}
        {apiError ? (
          <div role="alert" className="border-b border-removed/40 bg-removed/10 px-5 py-2 text-sm">{apiError} Start everything with <code className="font-mono">start.cmd</code>.</div>
        ) : null}

        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 outline-none sm:px-6 lg:px-8 lg:py-8">{children}</main>
      </div>

      <Dialog open={menu} onClose={() => setMenu(false)} title="Menu" variant="drawer">
        <div className="mb-5 sm:hidden"><WorkspaceSwitch /></div>
        <NavList onNavigate={() => setMenu(false)} />
      </Dialog>
      <GuideDrawer />
      <CommandPalette open={palette} onClose={closePalette} />
    </div>
  );
}
