"""DEMO CONTENT - entirely fictional companies (".example" domains), ~3 months of weekly website states plus
recorded external news. Every page is rendered from a structured profile, so each extracted item has a verbatim
evidence excerpt. Week 12 is the demo anchor date (fixed, so recorded model outputs stay valid)."""
from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

ANCHOR = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
WEEKS = 13


def week_date(w: int) -> datetime:
    return ANCHOR - timedelta(days=7 * (WEEKS - 1 - w))


def F(name, desc):
    return {"name": name, "desc": desc}


def T(name, price, included):
    return {"name": name, "price": price, "included": list(included)}


def R(title, dept, loc):
    return {"title": title, "department": dept, "location": loc}


COMPANIES = [
    {
        "slug": "rotaly", "name": "Rotaly", "domain": "rotaly.example", "baseline": True, "theme": "sage",
        "pages": ["home", "features", "pricing", "careers"],
        "vp": "Shift scheduling your hourly team actually likes.",
        "tm": "Built for restaurants and retail chains with 10 to 500 hourly staff.",
        "features": [F("Drag-and-drop shift templates", "Build next week's schedule in minutes."),
                     F("Availability and time-off requests", "Staff set availability from their phone."),
                     F("Shift swap marketplace", "Employees trade shifts with manager approval."),
                     F("Mobile time clock with GPS", "Clock in only when on site."),
                     F("Labor cost reports", "See labor as a share of sales every day."),
                     F("Payroll export", "Send approved hours to your payroll provider."),
                     F("Team messaging", "Announcements and shift chat in one place.")],
        "tiers": [T("Starter", 2, ["Schedules", "Time-off requests", "Mobile app"]),
                  T("Plus", 4, ["Shift swap marketplace", "Labor cost reports", "Payroll export"]),
                  T("Business", None, ["SSO", "Multi-location dashboards", "Dedicated onboarding"])],
        "roles": [R("Senior Mobile Engineer", "Engineering", "Remote"),
                  R("Customer Success Manager", "Customer Success", "Lisbon"),
                  R("Account Executive", "Sales", "London")],
        "changelog": [],
        "events": [(6, "add_feature", F("Compliance alerts", "Warn managers before a schedule breaks local labor law."))],
    },
    {
        "slug": "shiftwell", "name": "Shiftwell", "domain": "shiftwell.example", "baseline": False, "theme": "ocean",
        "pages": ["home", "features", "pricing", "careers", "changelog"],
        "vp": "Smart staff scheduling for busy restaurants.",
        "tm": "Made for restaurant groups and hospitality teams.",
        "features": [F("Auto-scheduling from sales forecasts", "Staff to demand, not to habit."),
                     F("Shift swap marketplace", "Swaps approved in one tap."),
                     F("Mobile time clock", "Clock in from the staff app."),
                     F("Tip pooling", "Split tips fairly by hours worked."),
                     F("Labor cost reports", "Daily labor percentage by location."),
                     F("POS integrations", "Connects to the major restaurant POS systems.")],
        "tiers": [T("Basic", 3, ["Schedules", "Mobile time clock"]),
                  T("Pro", 4, ["Auto-scheduling", "Tip pooling", "POS integrations"])],
        "roles": [R("Backend Engineer", "Engineering", "Remote"), R("Product Designer", "Design", "Remote"),
                  R("Account Executive", "Sales", "Chicago")],
        "changelog": [("August 2026", "POS integrations", "Two new restaurant POS connectors.")],
        "events": [
            (3, "set_price", "Pro", 5),
            (6, "add_tier", T("Enterprise", None, ["SSO", "Audit log", "Dedicated success manager"])),
            (8, "set_vp", "Scheduling and credential tracking for healthcare clinics."),
            (8, "set_tm", "Built for clinics, care homes and outpatient networks."),
            (8, "add_feature", F("Credential expiry tracking", "Never schedule a nurse with an expired licence.")),
            (8, "add_changelog", ("October 2026", "Credential expiry tracking", "Track licences and certifications.")),
            (9, "add_role", R("Account Executive, Healthcare", "Sales", "Boston")),
            (9, "add_role", R("Sales Engineer, Healthcare", "Sales", "Boston")),
            (9, "add_role", R("Head of Healthcare Partnerships", "Partnerships", "Boston")),
            (9, "add_role", R("Implementation Manager", "Customer Success", "Boston")),
            (11, "remove_feature", "Tip pooling"),
            (11, "remove_included", "Pro", "Tip pooling"),
        ],
    },
    {
        "slug": "crewloop", "name": "Crewloop", "domain": "crewloop.example", "baseline": False, "theme": "sand",
        "pages": ["home", "features", "pricing", "careers", "changelog"],
        "vp": "Scheduling that fills open shifts in minutes.",
        "tm": "For retail and franchise teams with high turnover.",
        "features": [F("Open shift broadcasting", "Push an open shift to every qualified employee."),
                     F("Shift swap marketplace", "Self-service swaps with rules."),
                     F("Availability and time-off requests", "Collected in the app, not on paper."),
                     F("Payroll export", "CSV and direct payroll connectors."),
                     F("Manager mobile app", "Approve everything on the go.")],
        "tiers": [T("Free", 0, ["Up to 15 staff", "Schedules"]),
                  T("Team", 3, ["Open shift broadcasting", "Payroll export"]),
                  T("Business", 6, ["Multi-location", "Advanced permissions"])],
        "roles": [R("Frontend Engineer", "Engineering", "Remote"), R("Growth Marketer", "Marketing", "Remote")],
        "changelog": [("August 2026", "Open shift broadcasting", "Fill gaps faster with targeted alerts.")],
        "events": [
            (2, "add_feature", F("AI shift swap suggestions", "Suggests the best colleague to take a shift.")),
            (2, "add_included", "Business", "AI shift swap suggestions"),
            (2, "add_changelog", ("September 2026", "AI shift swap suggestions", "Smarter swaps, fewer gaps.")),
            (5, "remove_feature", "Payroll export"),
            (5, "remove_included", "Team", "Payroll export"),
            (11, "set_theme", "sand-redesign"),
            (12, "add_role", R("Machine Learning Engineer", "Engineering", "Remote")),
        ],
    },
    {
        "slug": "rostermint", "name": "Rostermint", "domain": "rostermint.example", "baseline": False, "theme": "mint",
        "pages": ["home", "features", "pricing", "careers"],
        "vp": "The simplest rota app for small teams.",
        "tm": "For independent cafes, salons and shops.",
        "features": [F("Weekly rota builder", "Copy last week and adjust."),
                     F("Time-off requests", "Requests and approvals in one list."),
                     F("Mobile time clock", "Clock in from any phone."),
                     F("Team messaging", "One group chat per location.")],
        "tiers": [T("Free", 0, ["Up to 10 staff", "Weekly rota builder"]),
                  T("Essentials", 2, ["Unlimited staff", "Mobile time clock", "Team messaging"])],
        "roles": [R("Support Specialist", "Support", "Dublin"), R("Full-stack Engineer", "Engineering", "Dublin"),
                  R("Marketing Lead", "Marketing", "Dublin"), R("Sales Development Representative", "Sales", "Dublin")],
        "changelog": [],
        "events": [
            (4, "remove_tier", "Free"),
            (4, "set_price", "Essentials", 2.5),
            (6, "remove_role", "Marketing Lead"),
            (6, "remove_role", "Sales Development Representative"),
            (9, "add_feature", F("Time clock kiosk mode", "Turn a tablet into a shared time clock.")),
        ],
    },
    {
        "slug": "clockyard", "name": "Clockyard", "domain": "clockyard.example", "baseline": False, "theme": "slate",
        "pages": ["home", "features", "pricing", "careers"],
        "vp": "Time tracking and scheduling in one place.",
        "tm": "For field service and construction crews.",
        "features": [F("GPS time clock", "Verified clock-ins on every job site."),
                     F("Job costing", "Hours and costs per job, live."),
                     F("Crew scheduling", "Assign crews to jobs on a map."),
                     F("Offline mode", "Works without signal; syncs later.")],
        "tiers": [T("Starter", 3, ["GPS time clock", "Crew scheduling"]),
                  T("Pro", 7, ["Job costing", "Offline mode", "Integrations"])],
        "roles": [R("Android Engineer", "Engineering", "Austin"), R("Customer Support Specialist", "Support", "Austin")],
        "changelog": [],
        "events": [
            (5, "set_price", "Starter", 2),
            (10, "add_feature", F("Labor cost forecasting", "Forecast crew cost before you bid.")),
            (10, "add_included", "Pro", "Labor cost forecasting"),
        ],
    },
]


def state(c: dict, w: int) -> dict:
    """The company's website content in week w (events with week <= w applied)."""
    s = copy.deepcopy({k: c[k] for k in ("vp", "tm", "features", "tiers", "roles", "changelog", "theme")})
    for ev in c["events"]:
        if ev[0] > w:
            continue
        op, args = ev[1], ev[2:]
        if op == "set_vp":
            s["vp"] = args[0]
        elif op == "set_tm":
            s["tm"] = args[0]
        elif op == "set_theme":
            s["theme"] = args[0]
        elif op == "add_feature":
            s["features"].append(args[0])
        elif op == "remove_feature":
            s["features"] = [f for f in s["features"] if f["name"] != args[0]]
        elif op == "set_price":
            next(t for t in s["tiers"] if t["name"] == args[0])["price"] = args[1]
        elif op == "add_tier":
            s["tiers"].append(args[0])
        elif op == "remove_tier":
            s["tiers"] = [t for t in s["tiers"] if t["name"] != args[0]]
        elif op == "add_included":
            next(t for t in s["tiers"] if t["name"] == args[0])["included"].append(args[1])
        elif op == "remove_included":
            t = next(t for t in s["tiers"] if t["name"] == args[0])
            t["included"] = [i for i in t["included"] if i != args[1]]
        elif op == "add_role":
            s["roles"].append(args[0])
        elif op == "remove_role":
            s["roles"] = [r for r in s["roles"] if r["title"] != args[0]]
        elif op == "add_changelog":
            s["changelog"].insert(0, args[0])
    return s


# ---- recorded external news (connector responses), dates inside the 3-month window --------------------------------
def d(w: int, day: int = 1) -> datetime:
    return week_date(w) - timedelta(days=7 - day)


NEWS = {
    "shiftwell": {
        "gdelt": [
            ("https://techcrunch.com/2026/10/20/shiftwell-raises-25m-series-b/", "Shiftwell raises $25M Series B to "
             "bring smart scheduling to healthcare", "techcrunch.com", d(7, 2)),
            ("https://venturebeat.com/business/shiftwell-lands-25-million-for-clinic-scheduling/", "Scheduling startup "
             "Shiftwell lands $25 million for clinic scheduling", "venturebeat.com", d(7, 3)),
            ("https://www.businesswire.com/news/home/20261110/shiftwell-chief-product-officer", "Shiftwell Appoints "
             "Former Health-Tech Executive as Chief Product Officer", "businesswire.com", d(10, 2)),
            ("https://www.localnews.example/shiftwell-plumbing-wins-award", "Shiftwell Plumbing wins county small "
             "business award", "localnews.example", d(9, 4)),
        ],
        "gnews": [
            ("https://news.google.com/rss/articles/SHIFTWELL-25M", "Shiftwell raises $25M Series B to bring smart "
             "scheduling to healthcare", "TechCrunch", "https://techcrunch.com", d(7, 2),
             "The restaurant scheduling company is moving into clinics and care homes."),
        ],
        "hn": [], "reddit": [],
    },
    "crewloop": {
        "gdelt": [],
        "gnews": [
            ("https://crewloop.example/blog/ai-shift-swap-suggestions", "Introducing AI shift swap suggestions",
             "Crewloop Blog", "https://crewloop.example", d(2, 3), "Crewloop now suggests who should take a shift."),
        ],
        "hn": [("46100001", "Show HN: Crewloop – AI shift swap suggestions for hourly teams",
                "https://crewloop.example/blog/ai-shift-swap-suggestions", d(2, 4), None)],
        "reddit": [
            ("r1", "Crewloop removed payroll export from the Team plan?", "smallbusiness",
             "Annoying, now we have to upgrade or export by hand. Disappointed.", d(5, 5)),
            ("r2", "Crewloop open shift alerts are great for our stores", "retailmanagers",
             "Fill rate is up a lot, the app is easy for staff.", d(9, 2)),
        ],
    },
    "rostermint": {
        "gdelt": [
            ("https://www.siliconrepublic.com/start-ups/rostermint-cuts-staff-drops-free-plan", "Rostermint lays off "
             "staff as it drops its free plan", "siliconrepublic.com", d(6, 2)),
            ("https://www.foodtrade.example/rostermint-candy-co-new-factory", "Rostermint Candy Co. opens a new "
             "factory in Cork", "foodtrade.example", d(8, 1)),
        ],
        "gnews": [], "hn": [], "reddit": [],
    },
    "clockyard": {
        "gdelt": [
            ("https://www.constructiondive.com/news/clockyard-partners-with-buildpay/", "Clockyard partners with "
             "BuildPay for construction payroll", "constructiondive.com", d(10, 3)),
        ],
        "gnews": [], "hn": [], "reddit": [],
        "wikidata": {"id": "Q190000001", "label": "Clockyard", "description": "American time-tracking software company",
                     "founded": "2018", "hq": "Austin", "employees": "60", "industry": "workforce management software",
                     "website": "https://clockyard.example"},
        "github": {"login": "clockyard", "blog": "https://clockyard.example",
                   "repos": [("clockyard/geofence-kit", "Geofencing helpers for mobile time clocks", 820),
                             ("clockyard/offline-sync", "Offline-first sync for field apps", 240)],
                   "release": ("v3.1.0", "Faster geofence checks.", d(11, 2))},
    },
    "rotaly": {"gdelt": [], "gnews": [], "hn": [], "reddit": []},
}

ASK_EXAMPLES = [
    "How much does Shiftwell charge for the Pro plan now?",
    "Which competitors launched AI features in the last three months?",
    "Did Shiftwell raise funding recently?",
    "Who is Shiftwell hiring, and where?",
    "Which competitor dropped its free plan?",
    "What is Rostermint's office address?",
]
