from evaluation.fixture_server import FIXTURES

from rivalwatch.cleaner import clean


def test_strips_nav_footer_scripts_and_cookie_banner():
    html = """<html><head><title>T</title><style>p{}</style></head><body>
    <div id="cookie-banner">We use cookies</div><nav><a>Home</a></nav>
    <main><h1>Hello</h1><p>World <b>bold</b> text</p></main><footer>(c) 2026</footer>
    <script>var x=1</script></body></html>"""
    page = clean(html)
    assert page.title == "T"
    assert page.text == "Hello\nWorld bold text"


def test_formatting_only_and_visual_only_keep_the_same_hash():
    for rel in ("heldout/stackpulse/{v}/changelog.html", "tuning/ledgerly/{v}/changelog.html",
                "heldout/quillbase/{v}/careers.html"):
        a = clean((FIXTURES / rel.format(v="before")).read_text("utf-8"))
        b = clean((FIXTURES / rel.format(v="after")).read_text("utf-8"))
        assert a.content_hash == b.content_hash, rel


def test_seeded_change_changes_the_hash():
    a = clean((FIXTURES / "tuning/ledgerly/before/pricing.html").read_text("utf-8"))
    b = clean((FIXTURES / "tuning/ledgerly/after/pricing.html").read_text("utf-8"))
    assert a.content_hash != b.content_hash
    assert "$35 / month" in b.text
