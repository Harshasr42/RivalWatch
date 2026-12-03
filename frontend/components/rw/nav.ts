import {
  Activity, BookOpenText, Building2, FlaskConical, GitCompareArrows, Gauge, History, Compass, Radio, Settings2, Swords, type LucideIcon,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon; key: string; group: string; desc: string; secondary?: boolean };

export const NAV: NavItem[] = [
  { href: "/command", label: "Command centre", icon: Gauge, key: "c", group: "Watch", desc: "This week’s moves, alerts, reviews, health" },
  { href: "/competitors", label: "Competitors", icon: Building2, key: "p", group: "Watch", desc: "Companies, tracked pages, schedules, run now" },
  { href: "/runs", label: "Runs", icon: Activity, key: "r", group: "Watch", desc: "Run log and the live algorithm view" },
  { href: "/history", label: "History & diff", icon: History, key: "h", group: "Watch", desc: "Snapshot timeline, compare any two versions" },
  { href: "/moves", label: "Moves", icon: Radio, key: "m", group: "Understand", desc: "Strategic moves and website changes to confirm or reject" },
  { href: "/battlecards", label: "Battlecards", icon: Swords, key: "b", group: "Understand", desc: "Cited battlecards per competitor, positioning, PDF export" },
  { href: "/alerts", label: "Alerts", icon: Compass, key: "l", group: "Understand", desc: "Alert inbox, rules, Telegram / email" },
  { href: "/settings", label: "Settings", icon: Settings2, key: "s", group: "System", desc: "Models, retry/delay, schedules, workspace, export" },
  { href: "/evaluation", label: "Evaluation", icon: FlaskConical, key: "e", group: "System", desc: "Measured results (blind held-out set)", secondary: true },
  { href: "/methodology", label: "Methodology", icon: BookOpenText, key: "y", group: "System", desc: "Architecture, algorithm, ethics, limitations", secondary: true },
];

export const GROUPS = ["Watch", "Understand", "System"] as const;
export const DIFF_ICON = GitCompareArrows;
