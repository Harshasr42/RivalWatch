"""Demo: serve the fixture sites on fixed ports (8101-8103). Type 'before' / 'after' + Enter to switch versions.

    backend\\.venv\\Scripts\\python -m evaluation.serve_fixtures
"""
import sys

from .fixture_server import FixtureServer


def main() -> None:
    with FixtureServer(base_port=8101) as s:
        for site, origin in s.origins.items():
            print(f"{site:<11} {origin}")
        print("version: before  (type before/after + Enter, or quit)", flush=True)
        for line in sys.stdin:
            cmd = line.strip().lower()
            if cmd in ("before", "after"):
                s.version = cmd
                print(f"version: {cmd}", flush=True)
            elif cmd in ("quit", "exit"):
                break


if __name__ == "__main__":
    main()
