"""Create a Windows x64 CPython 3.14 plugin using the public host CLI."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent


def stage(stage_root, vendors):
    for script in ("make_catalog.py", "manifest.py"):
        subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT/script)], check=True)
    manifest = json.loads((ROOT/"plugin.json").read_text(encoding="utf-8-sig"))
    files = manifest["worker"]["files"]
    for name in [*files, "panel.json"]:
        shutil.copy2(ROOT/name, stage_root/name)
    for vendor in vendors:
        for src in sorted(vendor.rglob("*")):
            if not src.is_file():
                continue
            relative = src.relative_to(vendor)
            if (any(p in ("tests","test","__pycache__","bin") for p in relative.parts)
                    or src.suffix.lower() in (".whl",".pyc",".pyo")):
                continue
            dst = stage_root/"vendor"/relative
            if dst.exists():
                if src.read_bytes() != dst.read_bytes() and src.name not in ("RECORD", "INSTALLER"):
                    raise ValueError(f"Conflicting shared dependency: {relative}")
                continue
            dst.parent.mkdir(exist_ok=True,parents=True)
            shutil.copy2(src,dst)
            files.append(dst.relative_to(stage_root).as_posix())
    for dist in (ROOT/"requirements.txt").read_text().splitlines():
        package,version = dist.split("==")
        if not (stage_root/"vendor"/f"{package}-{version}.dist-info"/"METADATA").exists():
            raise ValueError(f"Missing dependency: {dist}")
    (stage_root/"plugin.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    print("Declared worker files:",len(files),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host",required=True,type=Path,help="GeoPreviewer.Mcp.exe")
    parser.add_argument("--vendor",action="append",type=Path,help="Pre-installed dependency directory. Repeat to combine.")
    parser.add_argument("--output",type=Path,required=True,help="New .gpplugin file")
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists() or out.suffix.lower() != ".gpplugin":
        parser.error("Use a new .gpplugin output path")
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as base:
        root = Path(base)
        vendors = args.vendor
        if not vendors:
            vendors = [root/"dependencies"]
            subprocess.run([sys.executable, "-m", "pip", "install", "--ignore-installed",
                            "--python-version", "3.14", "--platform", "win_amd64", "--implementation", "cp",
                            "--only-binary=:all:", "--no-compile", "--target", str(vendors[0]),
                            "-r", str(ROOT/"requirements.txt")],check=True)
        staging = root/"geo.spatial"
        staging.mkdir()
        stage(staging,vendors)
        def cli(*arguments):
            return json.loads(subprocess.check_output([args.host.resolve(),"--plugin",*arguments],encoding="utf-8"))
        digest = cli("pack",staging,out)["digest"]
        if cli("validate",out)["digest"] != digest:
            raise ValueError("Package failed digest verification")
        with out.open("rb") as f:
            sha = hashlib.file_digest(f,"sha256").hexdigest()
        print(json.dumps(dict(path=str(out),bytes=out.stat().st_size,digest=digest,sha256=sha)))


if __name__ == "__main__":
    main()

