"""Build an offline x64 distribution with official CPython, Qt and Vosk binaries."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def fetch(dep, cache):
    dest = cache / dep["file"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.is_file():
        url = dep.get("url")
        if not url:
            with urlopen("https://pypi.org/pypi/" + dep["pypi"] + "/json", timeout=45) as r:
                url = next(a["url"] for a in json.load(r)["urls"] if a["filename"] == dest.name)
        with urlopen(url, timeout=120) as r, dest.with_suffix(".part").open("wb") as out:
            shutil.copyfileobj(r, out)
        dest.with_suffix(".part").replace(dest)
    with dest.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if digest != dep["sha256"]:
        raise ValueError(f"Проверка SHA-256 не пройдена: {dest}")
    return dest


def stage_runtime(tmp, stage):
    runtime = stage / "runtime"
    site = runtime / "Lib/site-packages"
    for dep in json.loads((ROOT / "packaging/dependencies.json").read_text()):
        path = fetch(dep, tmp)
        with zipfile.ZipFile(path) as z:
            if path.name == "python.zip":
                z.extractall(runtime)
            elif path.suffix == ".zip":
                from prepare_models import extract_model

                extract_model(path, stage / "models")
            elif path.name.startswith("vosk-"):
                for name in z.namelist():
                    if name.endswith(".dll"):
                        dest = runtime / "native" / Path(name).name
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(z.read(name))
            elif path.name.startswith("PySide6_"):
                needed = {
                    "QtCore.pyd",
                    "QtGui.pyd",
                    "QtWidgets.pyd",
                    "QtSvg.pyd",
                    "Qt6Core.dll",
                    "Qt6Gui.dll",
                    "Qt6Widgets.dll",
                    "Qt6Svg.dll",
                    "pyside6.abi3.dll",
                    "qwindows.dll",
                    "qoffscreen.dll",
                    "qjpeg.dll",
                    "qico.dll",
                    "qsvg.dll",
                }
                for name in z.namelist():
                    base = Path(name).name
                    if (
                        base in needed
                        or name.endswith(".py")
                        or ".dist-info/" in name
                        or base.startswith(("msvcp140", "vcruntime140", "concrt140"))
                    ):
                        z.extract(name, site)
            else:
                z.extractall(site)
    (runtime / "python311._pth").write_text(
        "python311.zip\n.\n..\nLib/site-packages\nimport site\n", encoding="ascii"
    )
    for name in ("msvcp140.dll", "vcruntime140_1.dll"):
        shutil.copy2(site / "PySide6" / name, runtime / name)
    (stage / "runtime/qt.conf").write_text(
        "[Paths]\nPlugins=Lib/site-packages/PySide6/plugins\n", encoding="ascii"
    )


def package(tmp, out, makensis, work):
    stage = work / "DotaVoiceControl"
    stage.mkdir(parents=True, exist_ok=True)
    stage_runtime(tmp, stage)
    for name in ["dvc", "assets", "licenses"]:
        shutil.copytree(
            ROOT / name,
            stage / name,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    for name in ["main.py", "README.md"]:
        shutil.copy2(ROOT / name, stage / name)
    (stage / "tools").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "tools/latency_probe.py", stage / "tools")
    shutil.copytree(ROOT / "tests/fixtures", stage / "tests/fixtures")
    (stage / "docs").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "docs/guide.html", stage / "docs/guide.html")
    shutil.copy2(ROOT / "docs/guide.css", stage / "docs")
    defines = {"STAGE": stage, "PROJECT": ROOT, "OUT": out, "MANIFEST": work / "uninstall.nsh"}
    flags = ["/V2" if os.name == "nt" else "-V2"] + [
        ("/D" if os.name == "nt" else "-D") + k + "=" + str(v) for k, v in defines.items()
    ]

    def compile(name):
        subprocess.run([makensis, *flags, str(ROOT / "packaging" / name)], check=True)

    compile("launcher.nsi")
    files = sorted(p for p in stage.rglob("*") if p.is_file())

    def target(p):
        return "$INSTDIR\\" + str(p.relative_to(stage)).replace("/", "\\")

    with defines["MANIFEST"].open("w", encoding="utf-8-sig") as f:
        for p in files:
            print(f'Delete "{target(p)}"', file=f)
        for p in sorted(
            (p for p in stage.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True
        ):
            print(f'RMDir "{target(p)}"', file=f)
    compile("setup.nsi")
    with zipfile.ZipFile(
        out / "DotaVoiceControl-Portable-x64.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=5
    ) as z:
        for p in files:
            z.write(p, "DotaVoiceControl/" + p.relative_to(stage).as_posix())


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--cache", type=Path, default=ROOT / "build")
    args.add_argument("--out", type=Path, default=ROOT / "dist")
    args.add_argument("--makensis", default="makensis")
    ns = args.parse_args()
    ns.out.mkdir(parents=True, exist_ok=True)
    ns.cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="stage-", dir=ns.cache) as work:
        package(ns.cache.resolve(), ns.out.resolve(), ns.makensis, Path(work).resolve())
