"""Run against the locally built, reviewed spatial package in a disposable Windows installation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

import queue
import threading


class Client:
    """Minimal line-delimited JSON-RPC client for a single local MCP session."""

    def __init__(self, command, env):
        self.messages = queue.Queue()
        self.sequence = 0
        self.process = subprocess.Popen(command, env=env, text=True, encoding="utf8",
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.process.stdout:
            self.messages.put(line)
        self.messages.put(None)

    def send(self, method, params=None, notify=False):
        request = dict(jsonrpc="2.0", method=method, params=params or {})
        if not notify:
            self.sequence += 1
            request["id"] = self.sequence
        self.process.stdin.write(json.dumps(request) + "\n")
        self.process.stdin.flush()
        return self.sequence

    def receive(self, ident, timeout):
        deadline = time.monotonic() + timeout
        while True:
            line = self.messages.get(timeout=max(0, deadline - time.monotonic()))
            if line is None:
                raise EOFError("MCP server closed stdout")
            message = json.loads(line)
            if message.get("id") == ident:
                return message

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()


def run_integration(root,app,package,gdb,digest,extension=None,extension_digest=None):
    dest=root/"product"/"app"
    shutil.copytree(app,dest)
    exe=str(dest/"GeoPreviewer.Mcp.exe")
    env=dict(os.environ,GEOPREVIEWER_LOCAL_STATE_ROOT=str(root/"local"),
             GEOPREVIEWER_CONFIGURATION_ROOT=str(root/"config"),GEOPREVIEWER_PYTHON="")
    def cli(*args):
        p=subprocess.run([exe,"--plugin",*args],env=env,text=True,encoding="utf-8",capture_output=True,timeout=120)
        assert p.returncode==0,p.stderr
        return json.loads(p.stdout)
    info=cli("install",package)
    if info["digest"]!=digest or info["manifest"]["id"]!="geo.spatial":
        raise RuntimeError("Unexpected fixture")
    cli("enable","geo.spatial",digest,"--trust-python","--trust-worker")
    cli("mcp-enable","geo.spatial",digest)
    if extension:
        info=cli("install",extension)
        if info["digest"]!=extension_digest or info["manifest"]["id"]!="example.point":
            raise RuntimeError("Unexpected extension fixture")
        cli("enable","example.point",extension_digest,"--trust-python","--trust-worker")
        cli("mcp-enable","example.point",extension_digest)
    c=Client([exe,"--state-root",str(root/"state")],env)
    def call(name,**kwargs):
        reply=c.receive(c.send("tools/call",dict(name=name,arguments=kwargs)),timeout=60)
        assert "error" not in reply and not reply["result"]["isError"],reply
        return reply["result"]["structuredContent"]
    def run(tool,**kwargs):
        item=call(tool if tool.startswith("gp_") else "gp_geo_spatial_"+tool,**kwargs)
        deadline=time.monotonic()+120
        while item["status"] in ("queued","running"):
            assert time.monotonic()<deadline,item
            time.sleep(.25)
            item=call("geopreviewer_plugin_job",action="result",job_id=item["job_id"])
        assert item["status"]=="succeeded",item
        return item["result_id"],item["result"]
    try:
        hello=c.receive(c.send("initialize",dict(protocolVersion="2025-06-18",capabilities={},
            clientInfo=dict(name="spatial-analysis-tests",version="1.1.1"))),timeout=60)
        assert hello["result"]["protocolVersion"]=="2025-06-18",hello
        c.send("notifications/initialized",notify=True)
        names=[t["name"] for t in c.receive(c.send("tools/list"),timeout=60)["result"]["tools"]]
        assert all("gp_geo_spatial_"+t in names for t in ["execute","raster","catalog"])
        if extension:
            assert "gp_example_point_execute" in names
            _,point=run("gp_example_point_execute",algorithm="point_xy",longitude=116.391,latitude=39.907)
            feature=json.loads(Path(point["path"]).read_text(encoding="utf8"))["features"][0]
            assert feature["geometry"]["coordinates"]==[116.391,39.907]
            print("extension",feature,flush=True)
        _,catalog=run("catalog")
        expected=json.loads(Path(__file__).with_name("panel.json").read_text(encoding="utf8"))["toolbox"]
        assert [t["id"] for t in catalog["tools"]]==[t["id"] for t in expected]
        print("catalog",catalog["count"],flush=True)
        result={}
        for key,params in [
            ("buffer",dict(input=dict(path=gdb,layer="B_文物保护单位保护控制线",ids=[1,2]),distance=50,unit="米")),
            ("dissolve",dict(input_result="buffer")),
            ("clip",dict(input_result="dissolve",overlay=dict(path=gdb,layer="B_历史城区范围"))),
            ("intersect",dict(input_result="buffer",overlay=dict(path=gdb,layer="B_历史城区范围"))),
            ("spatial_join",dict(input_result="intersect",overlay=dict(path=gdb,layer="Z_文物保护单位_点"))),
            ("measure",dict(input_result="spatial_join"))]:
            if "input_result" in params:params["input_result"]=result[params["input_result"]]
            handle,body=run("execute",algorithm=key,**params)
            result[key]=handle
            assert Path(body["path"]).exists() and body["count"]>0
            print(key,body["count"],body["crs"],flush=True)
        assert call("geopreviewer_inspect_source",path=body["path"])["layers"][0]["row_count"]==body["count"]
        from PIL import Image
        tif=root/"test.tif"
        image=Image.new("L",(12,12))
        image.putdata(list(range(144)))
        from PIL.TiffImagePlugin import ImageFileDirectory_v2
        tags=ImageFileDirectory_v2()
        tags.tagtype.update({33550:12,33922:12,34735:3})
        tags[33550]=(1.,1.,0.)
        tags[33922]=(0.,0.,0.,0.,12.,0.)
        tags[34735]=(1,1,0,3,1024,0,1,1,1025,0,1,1,3072,0,1,3857)
        image.save(tif,tiffinfo=tags)
        _,body=run("raster",algorithm="relief",input=dict(path=str(tif)))
        assert body["maximum"]==26 and body["minimum"]==13,body
        print("relief",body,flush=True)
    finally:
        c.close()

if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="gp-analysis-") as tmp:
        run_integration(Path(tmp), Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(),
             str(Path(sys.argv[3]).resolve()),sys.argv[4],*sys.argv[5:])
