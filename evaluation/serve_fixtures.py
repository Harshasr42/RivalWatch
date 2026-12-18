"""Demo: serve the fixture sites on fixed ports (8101-8103). The API process needs ALLOW_PRIVATE_HOSTS=127.0.0.1:8101-8110
in .env to fetch them (the SSRF guard blocks loopback otherwise).

    backend\\.venv\\Scripts\\python -m evaluation.serve_fixtures --version before
Interactive: type before / after + Enter to switch. Without a console it just serves the given version.
"""
import argparse
import sys
import threading

from .fixture_server import FixtureServer


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", choices=["before", "after"], default="before")
    args = ap.parse_args()
    with FixtureServer(base_port=8101) as s:
        s.version = args.version
        for site, origin in s.origins.items():
            print(f"{site:<11} {origin}")
        print(f"version: {s.version}", flush=True)
        for line in sys.stdin or []:
            cmd = line.strip().lower()
            if cmd in ("before", "after"):
                s.version = cmd
                print(f"version: {cmd}", flush=True)
            elif cmd in ("quit", "exit"):
                return
        threading.Event().wait()  # stdin closed/NUL (background): keep serving until killed


if __name__ == "__main__":
    main()
