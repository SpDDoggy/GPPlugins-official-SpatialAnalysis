"""GeoPreviewer Spatial Analysis — Python Worker protocol v1."""
import json
import math
from pathlib import Path
import warnings

from geopreviewer import Plugin, ToolError

ROOT = Path(__file__).resolve().parent
plugin = Plugin()


def definitions():
    for name in ("algorithms.json", "raster.json"):
        if (ROOT / name).is_file():
            yield from json.loads((ROOT / name).read_text(encoding="utf-8-sig"))


TOOLS = {item["id"]:item for item in definitions()}


@plugin.tool("catalog")
def catalog(job):
    key = job.values.get("algorithm")
    if key:
        if key not in TOOLS:
            raise ToolError("unknown_algorithm", f"未知算法 {key}", recoverable=True)
        return TOOLS[key]
    return {"count":len(TOOLS), "tools":[{k:t[k] for k in ("id","title","group")} |
        {"command": t.get("command","execute")} for t in TOOLS.values()]}


def vector_params(job, tool):
    raw = job.values
    v = {"algorithm":tool["id"]}
    for key in ("output_name","unit"):
        if key in raw:
            v[key] = raw[key]
    for name, spec in (("input_result", "input"), ("overlay_result", "overlay")):
        if raw.get(name):
            if raw.get(spec):
                raise ValueError("图层与输入结果只能选择一项")
            v[spec] = job.read_result(raw[name])
    if any(p["type"] == "layers" for p in tool["parameters"]):
        if "input" in v:
            v["inputs"] = [v["input"], *raw.get("inputs", [])]
            if "overlay" in v or "overlay" in raw:
                v["inputs"].append(v.get("overlay") or raw["overlay"])
        elif "input" in raw and ("overlay" in v or "overlay" in raw):
            v["inputs"] = [raw["input"], v.get("overlay") or raw["overlay"]]
    for spec in tool["parameters"]:
        key, kind = spec["key"], spec["type"]
        value = v.get(key,raw.get(key,spec.get("value")))
        if value is None or value == "":
            if spec["required"]:
                raise ValueError("缺少参数：" + spec["label"])
            continue
        if kind == "choice" and value not in spec["options"]:
            raise ValueError("无效选项：" + spec["label"])
        if kind == "bool":
            if value not in (True,False,"true","false"):
                raise ValueError("无效开关：" + spec["label"])
            value = value in (True,"true")
        if kind in ("number","distance","integer"):
            value = float(value)
            if not math.isfinite(value):
                raise ValueError("无效数值：" + spec["label"])
            if kind == "integer":
                if not value.is_integer():
                    raise ValueError("需要整数：" + spec["label"])
                value = int(value)
        v[key] = value
    return v


@plugin.tool("execute")
@plugin.tool("raster")
def execute(job):
    key = job.values.get("algorithm")
    if key not in TOOLS:
        raise ToolError("unknown_algorithm", f"未知算法 {key}", recoverable=True)
    tool = TOOLS[key]
    command = tool.get("command","execute")
    if job.command != command:
        raise ToolError("wrong_command", f"请通过 {command} 调用此工具", recoverable=True)
    job.progress(.01)
    try:
        with warnings.catch_warnings(record=True) as reports:
            warnings.simplefilter("always", UserWarning)
            if command == "raster":
                from raster import register
                result = register[key](job, vector_params(job,tool))
            else:
                from vector import execute as run
                result = run(job, vector_params(job,tool), tool)
            if reports:
                result["warnings"] = list(dict.fromkeys(str(r.message)[:300] for r in reports))[:8]
        job.progress(1)
        return result
    except ToolError:
        raise
    except ImportError as ex:
        raise ToolError("missing_dependency", str(ex)) from ex
    except (ValueError, TypeError, KeyError, ArithmeticError, OSError, RuntimeError) as ex:
        raise ToolError("analysis_failed",str(ex)[:1200],recoverable=True) from ex


if __name__ == "__main__":
    plugin.serve()

