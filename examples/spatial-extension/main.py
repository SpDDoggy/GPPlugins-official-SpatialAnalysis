"""GeoPreviewer toolbox contribution using only the SDK and Python standard library."""

import json
import re

from geopreviewer import Plugin, ToolError

plugin = Plugin()


@plugin.tool("execute")
def point_xy(job):
    values = job.values
    if values["algorithm"] != "point_xy":
        raise ToolError("unknown_algorithm", "未知算法")
    x, y = values["longitude"], values["latitude"]
    if not (-180 <= x <= 180 and -90 <= y <= 90):
        raise ToolError("invalid_coordinate", "经度或纬度超出范围", recoverable=True)
    name = values.get("output_name", "经纬度建点").strip()
    if not name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith("."):
        raise ToolError("invalid_name", "请填写有效的输出名称", recoverable=True)
    path = job.output_path(name if name.lower().endswith(".geojson") else name + ".geojson")
    feature = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [x, y]},
        "properties": {"longitude": x, "latitude": y},
    }
    with path.open("x", encoding="utf-8") as stream:
        json.dump({"type": "FeatureCollection", "features": [feature]}, stream, allow_nan=False)
    return {"path": str(path), "count": 1}


if __name__ == "__main__":
    plugin.serve()
