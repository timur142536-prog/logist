"""Optional, explicit setup of the two immutable ONNX data files. No API key, no remote code."""

import argparse
import hashlib
import json
import shutil
import tempfile
import urllib.request
from pathlib import Path


def setup(folder: Path):
    manifest = json.loads(Path(__file__).with_name("e5-files.json").read_text())
    folder.mkdir(exist_ok=True, parents=True)
    for row in manifest["files"]:
        file = folder / Path(row["rfilename"]).name
        if file.is_file():
            with file.open("rb") as current:
                if (
                    hashlib.file_digest(current, "sha256").hexdigest()
                    != row["lfs"]["sha256"]
                ):
                    raise RuntimeError(f"Different file already exists at {file}")
            continue
        url = (
            "https://huggingface.co/Xenova/multilingual-e5-small/resolve/"
            + manifest["revision"]
            + "/"
            + row["rfilename"]
        )
        with tempfile.TemporaryFile(dir=folder) as temp:
            with urllib.request.urlopen(url, timeout=60) as response:
                shutil.copyfileobj(response, temp)
            temp.seek(0)
            if hashlib.file_digest(temp, "sha256").hexdigest() != row["lfs"]["sha256"]:
                raise RuntimeError("Unexpected model data")
            temp.seek(0)
            with file.open("xb") as target:
                shutil.copyfileobj(temp, target)
        print("Verified", file.name, file.stat().st_size)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("folder", type=Path)
    setup(cli.parse_args().folder)
