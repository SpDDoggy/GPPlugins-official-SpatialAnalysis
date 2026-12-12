# 矢量空间分析

在右侧「空间分析」中搜索中文名称或算法 ID，打开工具后填写输入并运行。桌面端可以勾选仅使用选中要素。结果保存为单图层 GeoPackage，可再次参与计算。MCP 工具与面板共用 [算法目录](algorithms.json) 和 [计算入口](main.py)。

## 从道路缓冲区到乡镇汇总

用道路中心线、住宅地块、乡镇行政区计算每个乡镇中距指定道路 500 米以内的住宅面积。以下顺序可以避免缓冲区互相重叠时重复累计，也避免把跨镇地块的整块面积分别算入两个乡镇。

1. 用「无效几何检查」查看输入。按需用「几何修复」生成新图层并复查，保留原件。
2. 用「按属性提取」分别筛出所需道路和住宅地块。核对实际分类字段与编码。
3. 在「缓冲区」中选择道路，距离填 500，单位选米，勾选「融合结果」。如果先做了分要素缓冲，另运行「融合」，分组字段留空。
4. 在「相交」中按顺序加入乡镇、住宅地块和融合后的缓冲区。输出选择面，保留所有属性。乡镇放在第一位，确保保留其原始分区字段名。
5. 对相交结果执行「几何量算」，使用重新计算的 `area_m2`。原始地块面积字段对应裁切前的地块，不能直接累计。
6. 在「融合」中按唯一的乡镇代码分组，选择 `area_m2` 作为求和字段。`sum_val` 为各组面积之和，单位平方米。`n_feat` 统计相交后的记录数。名称可能重复时，不要用名称代替代码。

若地块本身重叠，求和会重复累计重叠部分。需要统计不重复的覆盖面积时，先对住宅地块融合，再与乡镇和道路覆盖范围相交。没有命中的乡镇不会出现在相交结果中。

## MCP 请求

调用 `gp_geo_spatial_catalog`，传入 `{}` 列出所有工具，传入 `{"algorithm":"buffer"}` 查看字段、取值与单位。计算使用 `gp_geo_spatial_execute`。三个工具入口采用 Worker 任务协议，提交后用 `geopreviewer_plugin_job` 查询 `{"action":"result","job_id":"任务 ID"}`。只有状态为 `succeeded` 时才可使用结果。

下例的路径、图层名和要素编号需按本机数据替换。路径应指向本地实际数据源，GDB 指向整个目录。

```json
{
  "algorithm": "buffer",
  "input": {"path":"D:\\GIS\\规划.gdb","layer":"道路中心线","ids":[1,2]},
  "distance": 500,
  "unit": "米",
  "dissolve": true,
  "output_name": "道路500米"
}
```

把上一步的 `result_id` 放入 `input_result`，即可继续裁剪。`overlay_result` 同理。使用结果 ID 时保留原任务，直至所有依赖任务完成。

```json
{
  "algorithm": "clip",
  "input_result": "上一步的结果 ID",
  "overlay": {"path":"D:\\GIS\\研究区.shp"},
  "output_name": "研究区内道路覆盖"
}
```

相交、合并、追加的多图层输入使用 `inputs` 数组，至少两个图层。也可用 `input_result` 作为第一个输入，将后续图层放入 `inputs`。每个图层对象可传 `path`、`layer`、`ids` 和宿主 `table_id`。对于含多图层的 GDB 和 GeoPackage，`layer` 使用实际图层名，不能按宿主的表号推测 GDAL 图层顺序。

成功结果包括 `path`、`layer`、`count`、`geometry_type`、`crs`、`analysis_crs`、`inputs` 与 `field_count`。`path` 是任务目录内的文件，`output_name` 只接受名称。使用前核对 `warnings` 和记录数量。需要持久化时在释放任务前另存结果。无命中时可返回记录数为零的有效 GeoPackage。

## 数据与坐标

- Worker 直接支持本地 GDB、GeoPackage、SHP、GeoJSON、FlatGeobuf 和 MCP 的 `source_geometry` 快照。桌面端需要转换的格式或选择集由宿主先导出临时 GeoPackage。直接访问 MDB 时需先转换或使用源几何快照。
- `ids` 使用对应数据源的 FID。省略时读取全图层，空列表会被拒绝。选择集不能完整读取时终止。快照仅包含几何、源 ID 与坐标系，不含原始业务字段。
- 运算为二维平面计算。Z、M 不进入结果几何。米制投影优先沿用源坐标系。其他已知坐标系在本地范围内使用以输入中心建立的等距方位投影，再把结果投回源坐标系。这种平面量算存在投影变形。跨越较大区域或对面积精度要求高时，先选适合研究区的投影。缺失坐标系时不猜测米制换算。
- `unit` 可选米、千米或图层单位。米制运算先将千米换算成米。图层单位可能是度。跨图层运算按第一个输入对齐，要求所有图层都有可识别坐标系。
- 读取时保留业务属性并附带 `sa_src` 源 FID。重名字段使用前缀或序号区分。输出字段和临时源 ID 的含义以当前运算为准。整层矢量运算使用内存；大型输入宜先筛选或按区域拆分。

## 工具语义

| 组别 | 算法 ID | 计算约定 |
|---|---|---|
| 邻近分析 | `buffer`、`multi_ring_buffer` | 正距离外扩。多环结果为相邻缓冲面之差，第一环包含原始要素。`segments` 控制每象限的线段数 |
| 邻近分析 | `nearest`、`near_table`、`distance_matrix` | 按几何最短距离计算。`near_m` 为米，`near_rank` 从 1 开始。邻近表和距离矩阵输出含目标几何的长表。距离为零时最近连接以接触点表达。相同图层不会自动排除自身 |
| 叠加分析 | `clip`、`erase` | 使用相交的叠加要素并集进行裁剪或擦除，保留原始属性 |
| 叠加分析 | `intersect` | 默认保留最低输入维度。显式选低维度时计算边界相交，例如两个重叠面边界的交点或共边 |
| 叠加分析 | `union`、`identity`、`update`、`symmetric_difference` | 面图层运算。更新使用第二图层覆盖第一图层，标识只保留第一图层范围。存在同层重叠时可能保留多条匹配 |
| 空间连接 | `spatial_join`、`nearest_join`、`spatial_summary` | 以目标要素为左侧。关系「包含」表示目标包含连接要素。一对一保留首个匹配字段，匹配数和数值统计覆盖所有匹配。最近记录并列时取读取顺序靠前的一条 |
| 提取分析 | `extract_attribute`、`extract_location`、`extract_extent`、`split` | 单字段比较、按关系提取、与矩形相交即保留、用线分割线或面。按位置提取采用任一匹配即命中，包括相离关系 |
| 几何处理 | `dissolve`、`simplify`、`smooth`、`densify`、`snap`、`singlepart` | 分组融合、按容差简化、Chaikin 角点切割、按最大段长加密、吸附到参考几何顶点、拆分多部件 |
| 几何转换 | `points_to_line`、`lines_to_polygons`、`polygons_to_lines`、`feature_to_point`、`vertices` | 点按指定字段排序后连线；线转面仅构建闭合区域；顶点按坐标顺序提取，面环含闭合端点 |
| 几何构建 | `convex_hull`、`concave_hull`、`minimum_rectangle`、`minimum_circle`、`voronoi`、`delaunay` | 包络工具可分组。泰森多边形与三角网使用去重后的全部顶点 |
| 几何计算 | `measure`、`area`、`length`、`centroid`、`coordinates`、`bearing` | 平方米、米；面长度包含孔洞周长。坐标取质心。方位角按起终点连线从格网北顺时针量取 |
| 采样分析 | `random_points`、`points_along_lines`、`fishnet`、`hexagons` | 按面并集内三角形面积抽样；沿线从起点等间距取点；格网覆盖图层外包范围，可另行裁剪 |
| 数据管理 | `merge`、`append`、`reproject`、`sort`、`calculate` | 合并保留各层字段，追加以第一层字段为准并输出新文件。字段计算对数值列执行与常数的四则运算 |
| 拓扑检查 | `duplicates`、`deduplicate`、`overlaps`、`gaps`、`invalid`、`repair` | 按拓扑相等判重。重叠按要素对计算；缝隙仅检查面并集内部孔洞，不能判定开放缺口。修复后需核对几何类型 |
| 空间统计 | `mean_center`、`standard_distance`、`standard_ellipse`、`cluster` | 各要素质心等权。标准距离取均方根半径；椭圆半轴为协方差特征值乘 2 后开方。DBSCAN 使用质心距离，邻域含自身，噪声标为 -1 |

## 复核与扩展

[矢量测试](test_vector.py) 使用可核对的点、线、面验证工具可执行性、几何与属性、快照孔洞、投影与跨步骤引用。传入项目中的「成果矢量数据.gdb」还会执行六步真实数据计算。

[道路案例](test_pipeline.py) 接受「b_收资资料整理.gdb」和一个新的输出目录。案例按 DLLX 等于 120701、YDYHFLMC 等于城镇住宅用地进行筛选，在 EPSG:4522 下运算。运行后查看 `verification.json`，其中记录各步骤数量、分组 SQL、独立改变叠加顺序得到的面积与汇总结果。

新增算法时在 [make_catalog.py](make_catalog.py) 声明参数，在 [vector.py](vector.py) 注册处理路径，使用 [vector_io.py](vector_io.py) 读写数据。构建程序按目录生成面板与 MCP 工具清单。脚本源文件需加入 [manifest.py](manifest.py) 的 worker.files，第三方依赖放入独立 vendor 并保留许可。

