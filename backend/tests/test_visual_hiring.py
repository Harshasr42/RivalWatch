"""Feature 12 (visual diff) and feature 13 (hiring signals)."""
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from rivalwatch import hiring, store
from rivalwatch.api import create_app
from rivalwatch.visual_diff import compare_snapshots, diff_images


def _img(color="white", box=None, size=(400, 600)):
    im = Image.new("RGB", size, color)
    if box:
        ImageDraw.Draw(im).rectangle(box, fill="red")
    return im


def test_pixel_diff_regions():
    same = diff_images(_img(), _img())
    assert same.changed_pct == 0 and same.regions == []
    d = diff_images(_img(), _img(box=(100, 200, 199, 299)))
    assert len(d.regions) == 1
    r = d.regions[0]
    assert r["x"] <= 100 and r["y"] <= 200 and r["x"] + r["w"] >= 199 and r["y"] + r["h"] >= 299
    assert 0 < d.changed_pct < 10
    taller = diff_images(_img(), _img(box=(0, 620, 399, 699), size=(400, 700)))
    assert taller.regions and taller.regions[0]["y"] >= 608  # only the new bottom band differs (padding is white)


def test_visual_change_persisted_and_served(world, tmp_path):
    st, sessions, ids = world
    shots = st.screenshot_dir
    shots.mkdir(parents=True, exist_ok=True)
    _img().save(shots / "a.png")
    _img(box=(10, 10, 120, 80)).save(shots / "b.png")
    with sessions() as s:
        page = s.query(store.Page).filter_by(company_id=ids["ledgerly"]).first()
        a = store.Snapshot(page_id=page.id, url=page.url, status="ok", screenshot_path=str(shots / "a.png"))
        b = store.Snapshot(page_id=page.id, url=page.url, status="ok", screenshot_path=str(shots / "b.png"))
        s.add_all([a, b])
        s.commit()
        vc = compare_snapshots(s, a, b, shots / "diffs").value
        assert vc.significant and vc.regions and (shots / "diffs").exists()
        again = compare_snapshots(s, a, b, shots / "diffs").value
        assert again.id == vc.id
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    rows = c.get("/visual-changes", params={"company_id": ids["ledgerly"]}).json()
    assert rows[0]["regions"]
    for which in ("before", "after", "diff"):
        r = c.get(f"/visual-changes/{vc.id}/image", params={"which": which})
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"


def test_hiring_trend(world):
    st, sessions, ids = world
    with sessions() as s:
        h = hiring.company_hiring(s, ids["ledgerly"])
    assert h["series"] and h["series"][-1]["total"] == 4
    assert h["series"][-1]["by_department"]["Finance"] == 1
    t = h["trend"] or hiring.trend({"total": 2, "by_department": {"Engineering": 1, "Design": 1}, "by_location": {}},
                                   h["series"][-1])
    assert t["delta"] == 2 and t["label"] == "growing" and {"Finance", "Sales"} <= set(t["new_departments"])
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    assert c.get(f"/companies/{ids['ledgerly']}/hiring").json()["current_roles"]
    assert any(x["name"] == "Ledgerly" and x["open_roles"] == 4 for x in c.get("/hiring").json())


def test_department_inference_is_marked():
    assert hiring.department({"title": "Senior Backend Engineer"}) == ("Engineering", True)
    assert hiring.department({"title": "Account Executive", "department": "Sales"}) == ("Sales", False)
