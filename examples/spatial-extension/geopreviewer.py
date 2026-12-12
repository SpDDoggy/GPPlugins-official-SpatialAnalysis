"""GeoPreviewer Python plugin SDK. Protocol v1, standard library only."""

import json
import math
import sys
import traceback
from contextlib import redirect_stdout
from pathlib import Path


class ToolError(Exception):
    def __init__(self, code, message, *, recoverable=False):
        super().__init__(message)
        self.code = code
        self.recoverable = recoverable


def _encode(frame):
    line = json.dumps(frame, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(line.encode("utf-16-le")) > 2 * 65536:
        raise ToolError("response_too_large", "响应超出 64K 字符，请将大结果写入任务目录")
    return line


class Request:
    def __init__(self, payload, stream=None):
        self.payload = payload
        self.command = payload["command"]
        self.values = payload.get("values", {})
        self.context = payload.get("context", {})
        self.job_id = payload.get("job_id")
        self._stream = stream

    def progress(self, fraction):
        """Emit a progress frame for a worker job. Panel calls have no progress stream."""
        if not math.isfinite(fraction) or not 0 <= fraction <= 1:
            raise ValueError("进度范围为 0 到 1")
        if self._stream is not None:
            frame = {"event": "progress", "progress": float(fraction)}
            print(_encode(frame), file=self._stream, flush=True)

    def read_result(self, result_id):
        """Read a host-provided input by ID, never a user-supplied path."""
        path = self.payload.get("inputs", {}).get(result_id)
        if not path:
            raise ToolError("unknown_result", "找不到输入结果", recoverable=True)
        with open(path, "r", encoding="utf-8") as stream:
            return json.load(stream)

    def output_path(self, filename):
        """Return a path for a new file in this job's output directory."""
        directory = self.payload.get("output_directory")
        if not directory:
            raise ToolError("no_output_directory", "当前请求没有任务输出目录")
        if not filename or filename in (".", "..") or any(c in filename for c in "/\\:"):
            raise ValueError("请使用单个文件名")
        path = Path(directory) / filename
        if filename.rstrip(" .").casefold() == "result.json" or path.is_symlink() or path.exists():
            raise ValueError("输出文件已存在或由宿主保留")
        return path


class Plugin:
    def __init__(self):
        self._tools = {}

    def tool(self, name):
        def register(handler):
            if name in self._tools:
                raise ValueError(f"重复注册命令 {name}")
            self._tools[name] = handler
            return handler
        return register

    def _invoke(self, request):
        handler = self._tools.get(request.command)
        if handler is None:
            raise ToolError("unknown_command", "未知命令")
        with redirect_stdout(sys.stderr):
            result = handler(request)
        if not isinstance(result, dict) or result.get("event") == "progress":
            raise TypeError("工具应返回一个结果对象")
        return _encode(result)

    def serve(self):
        """Process newline-delimited worker requests until the host closes stdin."""
        for line in sys.stdin:
            try:
                payload = json.loads(line)
                if payload.get("protocol") != 1 or payload.get("source") != "mcp":
                    raise ToolError("unsupported_protocol", "不支持的请求协议")
                response = self._invoke(Request(payload, sys.stdout))
            except ToolError as error:
                response = _encode({"error": {"code": str(error.code)[:128],
                                              "message": str(error)[:2048],
                                              "recoverable": error.recoverable}})
            except Exception:
                traceback.print_exc(file=sys.stderr)
                response = _encode({"error": {"code": "python_error", "message": "Python 工具执行失败"}})
            print(response, flush=True)

    def run_panel(self):
        """Read one desktop request and return one result without worker framing."""
        try:
            response = self._invoke(Request(json.load(sys.stdin)))
        except (ToolError, ValueError) as error:
            raise SystemExit(str(error)) from None
        print(response, flush=True)
