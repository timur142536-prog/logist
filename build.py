"""Build a standalone HTML file and optionally a static site for same-origin E5."""

import argparse
import asyncio
import base64
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from backend.domain import Envelope, diff, extract
from backend.guide import DATA, EMPTY, PHRASES, UNRELATED
from backend.store import ROOT, Storage


def inline(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )


async def snapshot():
    with tempfile.TemporaryDirectory() as work:
        db = Storage("sqlite+aiosqlite:///" + str(Path(work) / "snapshot.sqlite"))
        try:
            await db.init()
            data = await db.all()
            for item in data:
                for ev in item["events"]:
                    ev.pop("at")
            return data
        finally:
            await db.engine.dispose()


def static_site(folder: Path, shell, replacements):
    """Keep code in immutable assets. Only non-executable JSON stays in the page."""
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError("Choose an empty directory for the web build.")
    assets = folder / "assets"
    assets.mkdir()

    def asset(suffix, body):
        digest = hashlib.sha256(body).hexdigest()[:16]
        name = f"{digest}.{suffix}"
        (assets / name).write_bytes(body)
        return name

    css = (ROOT / "demo/style.css").read_text(encoding="utf-8")
    for subset in ["latin", "cyrillic"]:
        data = (ROOT / "demo/fonts" / f"inter-{subset}-wght-normal.woff2").read_bytes()
        css = css.replace(f"data:font/woff2;base64,@@{subset}@@", asset("woff2", data))
    assert "@@" not in css
    style = asset("css", css.encode())
    code = asset("js", replacements["JS"].encode())
    text = shell.replace('data-runtime="offline"', 'data-runtime="public"', 1)
    text = text.replace(
        "<style>@@CSS@@</style>", f'<link rel="stylesheet" href="/assets/{style}">'
    )
    text = text.replace(
        "<script>@@JS@@</script>", f'<script src="/assets/{code}" defer></script>'
    )
    for key in ("SEED", "EXTRA", "RULES", "LICENSE"):
        text = text.replace("@@" + key + "@@", replacements[key])
    assert "@@" not in text and "<script>" not in text and "<style>" not in text
    (folder / "index.html").write_text(text, encoding="utf-8")
    (folder / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    shutil.copyfile(ROOT / "docs/desktop.jpg", folder / "preview.jpg")


def build(site=None):
    demo = ROOT / "demo"
    shell = (demo / "shell.html").read_text(encoding="utf-8")
    css = (demo / "style.css").read_text(encoding="utf-8")
    fonts = demo / "fonts"
    for subset in ["latin", "cyrillic"]:
        font = (fonts / f"inter-{subset}-wght-normal.woff2").read_bytes()
        css = css.replace("@@" + subset + "@@", base64.b64encode(font).decode("ascii"))
    data = asyncio.run(snapshot())
    extra = Envelope.model_validate_json(
        (ROOT / "examples/new.json").read_text(encoding="utf-8")
    )
    row = extra.model_dump(mode="json")
    parsed = extract(row["email"]).model_dump(mode="json")
    row.update(
        email_fields=parsed,
        conflicts=diff(parsed, row["invoice"]),
        choices={},
        crm=None,
        state="review",
        attempts=0,
        events=[{"kind": event} for event in ("received", "parsed", "review")],
    )
    replacements = {
        "CSS": css,
        "LICENSE": (fonts / "Inter-LICENSE.txt")
        .read_text(encoding="utf-8")
        .replace("--", "- -"),
        "SEED": inline(data),
        "EXTRA": inline(row),
        "RULES": inline(
            {"docs": DATA, "empty": EMPTY, "unrelated": UNRELATED, "phrases": PHRASES}
        ),
        "JS": (demo / "app.js")
        .read_text(encoding="utf-8")
        .replace("/* guide */", (demo / "guide.js").read_text(encoding="utf-8")),
    }
    if site:
        static_site(site, shell, replacements)
    for label, content in replacements.items():
        shell = shell.replace("@@" + label + "@@", content)
    assert "@@" not in shell
    (ROOT / "logist.html").write_text(shell, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--site",
        type=Path,
        help="Also emit public web assets into this empty directory",
    )
    build(parser.parse_args().site)
