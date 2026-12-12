"""Validate a source folder or a packed .gpplugin without third-party imports."""
import json
from pathlib import Path
import sys
from zipfile import ZipFile


def check(read):
    manifest = read("plugin.json")
    ui = read("toolbox.ui.json")
    panel, = manifest["contributes"]["panels"]
    items = read(panel["view"])["toolbox"]
    assert "toolbox.ui.json" in manifest["worker"]["files"]
    assert manifest["apiVersion"] == "1"
    assert panel["icon"] == "SpatialAnalysis" and panel["acceptsTools"]
    assert set(ui["optional"]) == {"toolbox.help", "toolbox.extensions"}
    definitions = read("algorithms.json") + read("raster.json")
    assert len(items) == len(definitions) == 86
    commands = {c["name"]: c["inputs"] for c in manifest["mcpTools"]}
    assert set(commands) == {"catalog", "execute", "raster"}
    for item, definition in zip(items, definitions, strict=True):
        assert item["icon"] and item["help"]
        assert {k:v for k,v in item.items() if k not in ("icon", "help")} == definition
        fields = commands[item.get("command", "execute")]
        for p in item["parameters"]:
            assert p["key"] in fields and "pick" not in p


if __name__ == "__main__":
    if len(sys.argv) > 1:
        with ZipFile(sys.argv[1]) as archive:
            check(lambda name: json.loads(archive.read(name)))
    else:
        check(lambda name: json.loads(Path(__file__).with_name(name).read_text(encoding="utf-8-sig")))
    print("Compatibility checks passed")
