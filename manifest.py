"""Build the public panel declaration and matching MCP schemas from one catalog."""
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parent
def save(name, obj):
    (ROOT/name).write_text(json.dumps(obj, indent=2, ensure_ascii=False)+"\n", encoding="utf8")

def p(key,label,kind="number",value=None,options=None,advanced=False):
    r = dict(key=key,label=label,type=kind,required=True)
    if value is not None:
        r["value"] = str(value)
    if options:
        r["options"] = options
    if advanced:
        r["advanced"] = True
    return r

def choice(key,label,*values):
    return p(key,label,"choice",values[0],list(values))

extra=[]
def add(key,title,*params):
    extra.append(dict(id=key,title=title,group=group,keywords=key.replace("_"," "),command="raster",parameters=list(params)))

src=p("input","输入栅格","raster")
vector=p("input","输入要素","layer")
band=p("band","波段","integer",1,advanced=True)
field=p("field","数值字段","field")
mask=p("overlay","区域要素","layer")
cell=p("cell","像元大小（图层单位）",value=100)
radius=p("radius","搜索半径（图层单位）",value=500)
group="空间统计"
for key,title in [("moran","全局莫兰指数"),("local_moran","局部莫兰指数"),("hotspots","热点分析")]:
    add(key,title,vector,field,p("neighbors","邻居数","integer",5))
add("kmeans","K 均值聚类",vector,p("classes","聚类数","integer",3))
group="密度分析"
for key,title in [("kernel","核密度"),("point_density","点密度"),("line_density","线密度")]:
    add(key,title,vector,radius,cell)
group="空间插值"
add("idw","反距离权重插值",vector,field,cell,p("power","幂次",value=2))
add("natural","自然邻域插值",vector,field,cell)
add("kriging","普通克里金插值",vector,field,cell,p("range","指数模型尺度（图层单位）",value=1000))
group="栅格分析"
add("raster_math","栅格计算器",src,p("other","第二栅格","raster"),choice("operation","运算","加","减","乘","除","归一化差值"),band)
add("reclass","重分类",src,p("breaks","分级断点（逗号分隔）","text","0,100,500"),band)
add("mask","掩膜提取",src,mask,band)
add("zonal","分区统计",src,mask,band)
add("resample","重采样",src,cell,choice("method","方法","双线性","最近邻","双三次"),band)
group="地形分析"
for key,title in [("slope","坡度"),("aspect","坡向"),("relief","起伏度"),("hillshade","山体阴影"),("contours","等高线")]:
    args = {"relief":[p("size","窗口边长（像元）","integer",3)],
            "hillshade":[p("azimuth","方位角",value=315),p("altitude","高度角",value=45)],
            "contours":[p("interval","等高距",value=10)]}.get(key,[])
    add(key,title,src,*args,band)
group="水文分析"
for key,title in [("fill","填洼"),("direction","流向"),("accumulation","汇流量"),("basins","流域划分"),("streams","河网提取")]:
    add(key,title,src,*([p("threshold","汇流阈值（像元）","integer",100)] if key=="streams" else []),band)
save("raster.json",extra)
vector_tools=json.loads((ROOT/"algorithms.json").read_text(encoding="utf-8-sig"))
tools=vector_tools+extra
presentation=json.loads((ROOT/"presentation.json").read_text(encoding="utf8"))
for tool in tools:
    entry=presentation[tool["id"]]
    if not entry["icon"].strip() or not entry["help"].strip():
        raise ValueError(f"Missing icon or help for {tool['id']}")
    tool.update(icon=entry["icon"],help=entry["help"])
save("panel.json",dict(children=[],toolbox=tools))
save("toolbox.ui.json",dict(optional=["toolbox.help","toolbox.extensions"],panels={}))

def arg(kind,label,**props):
    return dict(type=kind, description=label, **props)

def layer(label):
    return arg("object",label,properties=dict(path=arg("string","绝对路径",required=True),
        table_id=arg("integer","宿主表号"),layer=arg("string","源图层名"),ids=arg("array","源要素编号",items=arg("integer","要素 ID"),minItems=1)))

def schema(items):
    inputs=dict(algorithm=arg("string","算法 ID，使用 catalog 查询",required=True),
        input_result=arg("result","源几何快照或上一步分析结果"),output_name=arg("string","输出名称"))
    for t in items:
        for spec in t["parameters"]:
            kind,key,label=spec["type"],spec["key"],spec["label"]
            if kind in ("raster","layer"): value=layer(label)
            elif kind=="layers": value=arg("array",label,items=layer("图层"),minItems=1)
            else:
                value=arg({"integer":"integer","number":"number","distance":"number","bool":"boolean"}.get(kind,"string"), label)
                if kind=="distance": inputs["unit"]=arg("string","距离单位")
            if key in inputs: assert value["type"]==inputs[key]["type"],key
            inputs[key]=value
    if items is vector_tools: inputs["overlay_result"] = arg("result","叠加图层的快照或结果")
    assert len(inputs)<=32
    return inputs

manifest=dict(id="geo.spatial",name="空间分析",version="1.1.1",apiVersion="1",author="GeoPreviewer",
    permissions=["layers.read","selection.read","toolbox.results","worker.run","script.run","mcp.tools"],
    worker=dict(entries=dict(python="main.py"),lifetime="session",
        files=["main.py","geopreviewer.py","toolbox.ui.json","algorithms.json","raster.json","raster.py","vector_io.py","overlay.py","geometry.py","sampling.py","vector.py"]),
    contributes=dict(panels=[dict(id="analysis",title="空间分析",position="right",modes=["map"],icon="SpatialAnalysis",view="panel.json",acceptsTools=True)]),
    mcpTools=[dict(name="catalog",description="列出分析工具，传入 algorithm 查询参数、取值和单位",inputs=dict(algorithm=arg("string","算法 ID"))),
              dict(name="execute",description="矢量空间分析，使用 catalog 查看算法。输入图层需提供 path，多图层数据源还需 layer。",inputs=schema(vector_tools)),
              dict(name="raster",description="栅格、地形、水文、插值、密度及空间统计。用 catalog 查看算法参数。",inputs=schema(extra))])
save("plugin.json",manifest)
print(len(tools),"tools")
