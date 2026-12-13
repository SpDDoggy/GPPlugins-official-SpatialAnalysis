"""Validate an existing .gpplugin and create its marketplace release files."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=Path, required=True, help="GeoPreviewer.Mcp.exe")
    parser.add_argument("--package", type=Path, required=True, help="Existing .gpplugin file")
    args = parser.parse_args()
    package = args.package.resolve()
    source = json.loads((ROOT / "plugin.json").read_bytes())
    expected = f"SpatialAnalysis-{source['version']}.gpplugin"
    if package.name != expected or not package.is_file():
        parser.error(f"Expected {expected}")

    metadata = json.loads((ROOT / "marketplace.json").read_bytes())
    for name in (metadata["icon"], metadata["readme"], metadata["changelog"],
                 *metadata.get("screenshots", [])):
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file():
            parser.error(f"Invalid marketplace asset: {name}")

    result = json.loads(subprocess.check_output(
        [args.host.resolve(), "--plugin", "validate", package]))
    manifest = result["manifest"]
    for key in ("id", "version", "apiVersion"):
        if manifest[key] != source[key]:
            parser.error(f"Package {key} differs from plugin.json")
    # Run the legacy panel assertions even if the caller set PYTHONOPTIMIZE.
    subprocess.run([sys.executable, "-I", "-B", "-X", "utf8",
                    ROOT / "test_compat.py", package], check=True)

    with package.open("rb") as stream:
        sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    release = {
        "id": manifest["id"],
        "version": manifest["version"],
        "host": {"minVersion": "5.0.0", "maxVersionExclusive": "6.0.0"},
        "package": package.name,
        "sha256": sha256,
        "channel": "stable",
    }
    package.with_name("release.json").write_text(
        json.dumps(release, indent=2) + "\n", encoding="utf-8", newline="\n")
    package.with_name("SHA256SUMS").write_text(
        f"{sha256}  {package.name}\n", encoding="utf-8", newline="\n")
    print(f"{manifest['id']} {manifest['version']} digest={result['digest']} sha256={sha256}")


if __name__ == "__main__":
    main()
