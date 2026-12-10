"""Run after editing documentation or its navigation: python tools/update_sitemap.py"""
import json
import subprocess
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1] / "myvocal-api-docs"
ORIGIN = "https://docs.myvocal.ai"


def pages(items):
    for item in items:
        if isinstance(item, str):
            yield item
        else:
            yield from pages(item.get("pages", []))


def main():
    navigation = json.loads((ROOT / "mint.json").read_text(encoding="utf-8"))["navigation"]
    urlset = ET.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    for slug in sorted(set(pages(navigation))):
        if slug.startswith(("https://", "http://")):
            continue
        slug = slug.lstrip("/")
        source = next((p for ext in (".mdx", ".md") if (p := ROOT / (slug + ext)).is_file()), None)
        if source is None:
            raise ValueError(f"No documentation file for {slug}")
        url = ET.SubElement(urlset, "url")
        ET.SubElement(url, "loc").text = ORIGIN + "/" + quote(slug, safe="/-._~")
        date = subprocess.check_output(
            ["git", "log", "-1", "--format=%cI", "--", source.relative_to(ROOT).as_posix()],
            cwd=ROOT, text=True,
        ).strip()
        if date:
            ET.SubElement(url, "lastmod").text = date
    ET.indent(urlset)
    xml = ET.tostring(urlset, encoding="utf-8", xml_declaration=True)
    (ROOT / "sitemap.xml").write_bytes(xml + b"\n")


if __name__ == "__main__":
    main()
