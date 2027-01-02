import json
import re

from backend import config
from backend.zones import ZONES


def test_offline_copy_includes_every_page_file():
    worker = (config.FRONTEND / "sw.js").read_text(encoding="utf-8")
    listed = set(re.findall(r'"/([^"]+\.(?:js|json|css|svg|png|jpg))"', worker))
    files = {
        path.relative_to(config.FRONTEND).as_posix()
        for path in config.FRONTEND.rglob("*")
        if path.suffix in (".js", ".json", ".css")
    }
    assert files - {"sw.js"} <= listed
    assert all((config.FRONTEND / name).exists() for name in listed)


def test_offline_libraries_match_the_page():
    page = (config.FRONTEND / "index.html").read_text(encoding="utf-8")
    worker = (config.FRONTEND / "sw.js").read_text(encoding="utf-8")
    libraries = re.findall(r'(?:src|href)="(https://(?:unpkg|cdn\.jsdelivr)[^"]+)"', page)
    assert len(libraries) == 3 and all(address in worker for address in libraries)


def test_manifest_and_worker_are_served(client):
    manifest = client.get("/manifest.json").json()
    assert manifest["display"] == "standalone"
    for icon in manifest["icons"]:
        assert client.get(f"/{icon['src']}").content.startswith(b"\x89PNG")
    worker = client.get("/sw.js")
    assert worker.status_code == 200 and "javascript" in worker.headers["content-type"]
    assert json.loads(client.get("/hi.json").content)


def test_shared_links_show_a_picture_and_say_it_is_a_demo(client):
    page = client.get("/").text
    tags = dict(re.findall(r'<meta (?:property|name)="((?:og|twitter):[^"]+)" content="([^"]+)">', page))
    assert tags["og:title"] == re.search(r"<title>(.+)</title>", page)[1]
    assert "student demo" in tags["og:description"] and "Not an official warning service" in tags["og:description"]
    assert tags["twitter:card"] == "summary_large_image"
    assert tags["og:image"].startswith(tags["og:url"])
    picture = client.get("/" + tags["og:image"].removeprefix(tags["og:url"]))
    assert picture.status_code == 200 and picture.headers["content-type"] == tags["og:image:type"]
    # Some apps show no picture when the file is large.
    assert picture.content.startswith(b"\xff\xd8\xff") and len(picture.content) < 300_000


def test_hindi_reports_are_stored_exactly(client):
    text = "सड़क पर पानी भर गया है"
    data = {"hazard": "flood", "description": text, "lat": 19.08, "lon": 72.88}
    assert client.post("/api/reports", data=data).json()["description"] == text


def test_browsers_always_check_for_a_newer_page(client):
    for path in ("/", "/app.js", "/style.css"):
        first = client.get(path)
        assert first.headers["cache-control"] == "no-cache"
        again = client.get(path, headers={"If-None-Match": first.headers["etag"]})
        assert again.status_code == 304


def test_every_place_has_a_credited_photo():
    credits = json.loads((config.FRONTEND / "photos" / "credits.json").read_text(encoding="utf-8"))
    assert [item["zone"] for item in credits] == sorted(zone.id for zone in ZONES)
    for item in credits:
        photo = config.FRONTEND / "photos" / f"{item['zone']}.jpg"
        assert photo.read_bytes().startswith(b"\xff\xd8\xff") and photo.stat().st_size < 250_000
        assert item["author"] and item["subject"]
        assert re.match(r"(CC0|CC BY|Public domain)", item["licence"])
        assert item["page"].startswith("https://commons.wikimedia.org/")
