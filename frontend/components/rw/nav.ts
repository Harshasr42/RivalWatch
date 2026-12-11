import {
  Activity, BookOpenText, Building2, FlaskConical, GitCompareArrows, Gauge, History, Compass, Crosshair, Newspaper, Radio,
  ScanSearch, Settings2, Swords, MessageSquareText, type LucideIcon,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon; key: string; group: string; desc: string; secondary?: boolean };

// Single source for the sidebar, the mobile menu, the Ctrl+K palette and the g+letter shortcuts. Every route is listed:
// grouped by the three questions RivalWatch answers (what changed, why it matters, what to do) plus setup.
export const NAV: NavItem[] = [
  { href: "/command", label: "Command centre", icon: Gauge, key: "c", group: "Watch", desc: "This week’s moves, alerts, reviews, health" },
  { href: "/competitors", label: "Competitors", icon: Building2, key: "p", group: "Watch", desc: "Companies, tracked pages, Company 360, hiring, run now" },
  { href: "/history", label: "History & diff", icon: History, key: "h", group: "Watch", desc: "Snapshot timeline, text and visual diff of any two versions" },
  { href: "/runs", label: "Runs", icon: Activity, key: "r", group: "Watch", desc: "Run log and the live algorithm view" },
  { href: "/moves", label: "Moves & review", icon: Radio, key: "m", group: "Understand", desc: "Strategic moves and website changes to confirm or reject" },
  { href: "/positioning", label: "Positioning", icon: Crosshair, key: "o", group: "Understand", desc: "Feature matrix, pricing ladder, gaps vs your company" },
  { href: "/battlecards", label: "Battlecards", icon: Swords, key: "b", group: "Act", desc: "Cited battlecards per competitor, edit, PDF export" },
  { href: "/briefings", label: "Briefings", icon: Newspaper, key: "w", group: "Act", desc: "Weekly AI briefing with citations, MD/HTML/PDF" },
  { href: "/alerts", label: "Alerts", icon: Compass, key: "l", group: "Act", desc: "Alert inbox, rules, Telegram / email" },
  { href: "/ask", label: "Ask RivalWatch", icon: MessageSquareText, key: "a", group: "Act", desc: "Questions answered only from stored evidence, cited" },
  { href: "/discovery", label: "Find competitors", icon: ScanSearch, key: "d", group: "Setup", desc: "Suggested competitors from your company’s site; approve to track" },
  { href: "/settings", label: "Settings", icon: Settings2, key: "s", group: "Setup", desc: "Models, retry/delay, schedules, connectors, workspace, export" },
  { href: "/evaluation", label: "Evaluation", icon: FlaskConical, key: "e", group: "Setup", desc: "Measured results (blind held-out set)", secondary: true },
  { href: "/methodology", label: "Methodology", icon: BookOpenText, key: "y", group: "Setup", desc: "Architecture, algorithm, ethics, limitations", secondary: true },
];

export const GROUPS = ["Watch", "Understand", "Act", "Setup"] as const;
export const DIFF_ICON = GitCompareArrows;
