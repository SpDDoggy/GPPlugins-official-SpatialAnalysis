"""Build the vector tool catalog. Both the menu and the worker use algorithms.json."""
import json
from pathlib import Path


def param(key, label, type_, value=None, *, options=None, source=None, required=True, advanced=False):
    spec = dict(key=key, label=label, type=type_, required=required)
    if value is not None:
        spec["value"] = str(value)
    if options:
        spec["options"] = options
    if source:
        spec["source"] = source
    if advanced:
        spec["advanced"] = True
    return spec


def choice(key, label, *items):
    return param(key, label, "choice", items[0], options=list(items))


def length(label="距离", value=500):
    return param("distance", label, "distance", value, options=["米", "千米", "图层单位"])


def flag(key, label, checked=False):
    return param(key, label, "bool", "true" if checked else "false", required=False)


source = param("input", "输入要素", "layer")
target = param("input", "目标要素", "layer")
overlay = param("overlay", "叠加要素", "layer")
multiple = param("inputs", "输入要素", "layers")
group_field = param("field", "分组字段", "field", source="input", required=False)
sum_field = param("sum_field", "求和字段", "field", source="input", required=False)
relationship = choice("relation", "匹配关系", "相交", "包含", "位于", "接触", "重叠", "穿越", "覆盖", "相等", "相离")
keep_all = flag("keep_all", "保留所有目标要素", True)
field = param("field", "字段", "field", source="input")
fold = flag("dissolve", "融合结果")
seed = param("seed", "随机种子", "integer", 42, advanced=True)
count = param("count", "数量", "integer", 100)
tools = []


def add(key, title, *specs, keywords=""):
    tools.append(dict(id=key, title=title, group=group, keywords=(key.replace("_", " ") + " " + keywords).strip(),
                      parameters=list(specs) or [source]))


group = "邻近分析"
add("buffer", "缓冲区", source, length("缓冲距离"), fold,
    param("segments", "每象限线段数", "integer", 16, advanced=True), keywords="缓冲带")
add("multi_ring_buffer", "多环缓冲区", source, length("环间距"), param("count", "环数", "integer", 3), fold)
add("nearest", "最近要素", target, param("overlay", "邻近要素", "layer"), keywords="最近邻 near")
add("near_table", "邻近表", target, overlay, param("count", "邻近数量", "integer", 5))
add("distance_matrix", "距离矩阵", target, overlay)
group = "叠加分析"
add("clip", "裁剪", source, param("overlay", "裁剪要素", "layer"))
add("intersect", "相交", multiple, choice("dimension", "输出类型", "最低输入维度", "面", "线", "点"),
    flag("attributes", "保留所有属性", True), keywords="intersection")
for key, name in [("union","联合"),("erase","擦除"),("identity","标识"),("update","更新"),("symmetric_difference","对称差")]:
    add(key, name, source, overlay)
group = "空间连接"
add("spatial_join", "空间连接", target, param("overlay", "连接要素", "layer"),
    choice("join", "连接操作", "一对一", "一对多"), relationship, keep_all,
    param("sum_field", "连接求和字段", "field", source="overlay", required=False))
add("nearest_join", "最近邻连接", target, overlay)
add("spatial_summary", "空间汇总", target, overlay, relationship,
    param("sum_field", "统计字段", "field", source="overlay", required=False))
group = "提取分析"
add("extract_attribute", "按属性提取", source, field, choice("operator", "运算符", "等于", "不等于", "大于", "小于", "大于等于", "小于等于", "包含文本"),
    param("value", "属性值", "text"))
add("extract_location", "按位置提取", source, overlay, relationship, keywords="空间选择 select")
add("extract_extent", "按范围提取", source, param("extent", "范围 xmin,ymin,xmax,ymax", "text"))
add("split", "分割", source, param("overlay", "分割线", "layer"))
group = "几何处理"
add("dissolve", "融合", source, group_field, sum_field, keywords="合并边界")
add("simplify", "简化", source, length("容差", 1), flag("preserve", "保留拓扑", True))
add("smooth", "平滑", source, param("count", "迭代次数", "integer", 1))
add("densify", "加密", source, length("最大段长", 10))
add("snap", "捕捉", source, overlay, length("容差", 1))
add("singlepart", "多部件拆分", keywords="multipart to singlepart")
group = "几何转换"
add("points_to_line","点转线",source,group_field,param("sort_field","排序字段","field",source="input",required=False))
add("lines_to_polygons", "线转面")
add("polygons_to_lines", "面转线")
add("feature_to_point", "要素转点", source, flag("inside", "保证内部点", True))
add("vertices","顶点提取")
group = "几何构建"
for key,name in [("convex_hull","凸包"),("minimum_rectangle","最小外接矩形"),("minimum_circle","最小包围圆")]:
    add(key,name,source,group_field)
add("concave_hull","凹包",source,group_field,param("ratio","比例","number",0.5))
add("voronoi","泰森多边形",keywords="Thiessen")
add("delaunay","三角网",keywords="TIN")
group = "几何计算"
add("measure","几何量算",keywords="length area 面积 长度 周长")
add("area","面积")
add("length","长度")
add("centroid","质心")
add("coordinates","坐标")
add("bearing","方位角")
group = "采样分析"
add("random_points","随机点",source,count,seed)
add("points_along_lines","沿线采样",source,length("采样间距",100))
add("fishnet","规则格网",source,length("格网边长"),keywords="网格 grid")
add("hexagons","六边形格网",source,length("六边形边长"),keywords="蜂窝")
group = "数据管理"
add("merge","合并",multiple)
add("append","追加",multiple)
add("reproject","投影转换",source,param("target_crs","目标坐标系","text","EPSG:4326"))
add("sort","按字段排序",source,field,flag("descending","降序"))
add("calculate","字段计算",source,field,choice("operator","运算","加","减","乘","除"),param("operand","常数","number",1),param("column","输出字段","text","computed"))
group = "拓扑检查"
add("duplicates","查询重复要素")
add("deduplicate","删除重复要素")
add("overlaps","重叠检查")
add("gaps","缝隙检查")
add("invalid","无效几何检查",keywords="自相交")
add("repair","几何修复",keywords="make valid")
group = "空间统计"
add("mean_center","平均中心",source,group_field)
add("standard_distance","标准距离",source,group_field)
add("standard_ellipse","标准差椭圆",source,group_field)
add("cluster","密度聚类",source,length("搜索半径"),param("count","最少要素","integer",5),keywords="DBSCAN")

if __name__ == "__main__":
    Path(__file__).with_name("algorithms.json").write_text(
        json.dumps(tools, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(len(tools), sorted({x["key"] for t in tools for x in t["parameters"]}))

