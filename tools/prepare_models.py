"""Install the two pinned local models and tune endpoint silence for short commands."""

import argparse
import json
from pathlib import Path
import re
import zipfile


def extract_model(archive, destination):
    with zipfile.ZipFile(archive) as zip_file:
        zip_file.extractall(destination)
    conf = destination / archive.stem / "conf/model.conf"
    text = conf.read_text(encoding="utf8")
    for rule, delay in ((2, "0.28"), (3, "0.48"), (4, "0.72")):
        text = re.sub(
            rf"(--endpoint\.rule{rule}\.min-trailing-silence=)[\d.]+", lambda match: match[1] + delay, text
        )
    conf.write_text(text, encoding="utf8")


if __name__ == "__main__":
    from build_windows import ROOT, fetch

    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, default=ROOT / "build")
    parser.add_argument("--dest", type=Path, default=ROOT / "models")
    args = parser.parse_args()
    for dep in json.loads((ROOT / "packaging/dependencies.json").read_text()):
        if dep["file"].startswith("vosk-model-"):
            extract_model(fetch(dep, args.cache), args.dest)
