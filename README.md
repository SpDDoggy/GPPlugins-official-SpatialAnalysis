# 空间分析

[项目仓库](https://github.com/SpDDoggy/GPPlugins-official-SpatialAnalysis) · [版本下载](https://github.com/SpDDoggy/GPPlugins-official-SpatialAnalysis/releases) · [更新记录](CHANGELOG.md) · [问题反馈](https://github.com/SpDDoggy/GPPlugins-official-SpatialAnalysis/issues)

从缓冲区、叠加分析到栅格计算，17 组共 86 个工具可在地图工具箱或 MCP 中调用。

## 主要功能

- 邻近分析：创建缓冲区，查找最近要素，计算要素间的距离。
- 叠加分析：通过裁剪、相交和擦除提取目标区域。
- 栅格分析：对栅格数据进行计算，结合矢量要素提取像元值。
- 工具扩展：收藏常用工具，查看参数帮助，接入第三方工具。

## 运行环境

独立的 Windows x64 插件，包含 17 组 86 个工具。桌面右侧工具箱与 MCP 共用 Python Worker、参数目录和算法。插件自带计算依赖，使用 GeoPreviewer 的 CPython 3.14。

[矢量分析](VECTOR.md) · [工具箱接口](docs/toolbox.md) · [第三方扩展示例](examples/spatial-extension/README.md)

![工具箱与星标收藏](docs/toolbox-star.png) ![缓冲区帮助](docs/toolbox-help.png)

## 版本兼容

同一个 1.1.1 插件包保留基础面板中的帮助、图标与第三方扩展入口。支持能力协商的宿主可读取 toolbox.ui.json，旧宿主沿用原有面板。MCP 的工具名称、参数与算法保持不变。升级插件后需重新核对摘要与授权。

## 安装与启用

1. 安装支持 Python Worker、工具箱帮助和工具箱扩展的 GeoPreviewer 5。基础版本已验证 dev.20261213000539。
2. 在插件管理中安装 SpatialAnalysis-1.1.1.gpplugin。核对插件 ID geo.spatial、来源和摘要，启用并授权 Python 与 Worker。Worker 具有当前用户的操作系统权限。
3. 重启 GeoPreviewer，进入地图视图。如需向智能体提供工具，单独启用该插件的 MCP 权限并重连客户端。

也可在安装目录的 app 下用 PowerShell 操作。将路径和摘要替换为实际核对过的值。

```powershell
$pkg = 'D:\Plugins\SpatialAnalysis-1.1.1.gpplugin'
.\GeoPreviewer.Mcp.exe --plugin validate $pkg
.\GeoPreviewer.Mcp.exe --plugin install $pkg
$digest = Read-Host '输入已核对的插件内容摘要 digest'
.\GeoPreviewer.Mcp.exe --plugin enable geo.spatial $digest --trust-python --trust-worker
.\GeoPreviewer.Mcp.exe --plugin mcp-enable geo.spatial $digest
```

最后一行仅供 MCP 使用。插件内容摘要与下载文件的 SHA-256 用途不同。

## 在地图上运行

打开点图层，选择两个点。在右侧属性按钮下方打开「空间分析」，搜索 buffer，点击「缓冲区」。选择输入图层，仅使用选中要素，距离填 500，单位选米。勾选「添加到地图」，运行后可将结果作为「融合」的输入。

返回工具列表保留本次参数草稿。可收藏常用工具，在任务与历史中取消、重试、添加、移除或另存结果。移除仅从地图卸载。临时结果位于插件缓存，长期使用请指定输出文件夹或另存。任务与草稿按桌面会话管理。

桌面可由宿主将 MDB 或选择集转换为任务所用的临时 GeoPackage。直接经 MCP 读取 MDB 时，请先通过 geopreviewer_plugin_job 获取 source_geometry 快照，再传入 input_result。多图层 GDB 请指定 layer。

## 收藏、帮助与扩展

点击工具右侧的星形按钮收藏或取消收藏。点击问号打开帮助对话框，在参数页也能查阅用途、参数与默认值。

个人定制可以在当前设置文件同目录的 `plugins/geo.spatial/analysis.tools.json` 中写入以下内容，重启后生效。

```json
{"buffer":{"title":"道路缓冲区","group":"常用分析","keywords":"道路 影响范围"}}
```

可选键还有 icon、help 和 hidden。删除对应条目恢复默认。修改插件源码时，在 presentation.json 中维护图标与帮助，运行 build.py 重新打包并重新授权。

第三方插件可声明 dependencies 为 ["geo.spatial"]，面板设置 extendsToolbox 为 "geo.spatial::analysis"。安装版的 resources/plugin-sdk/toolbox.md 记录完整协议，examples/spatial-extension 提供经纬度建点示例。扩展使用自己的 Worker、缓存和 MCP 工具名称。停用扩展后重启，空间分析本身仍可使用。

## MCP 调用

先用 gp_geo_spatial_catalog 查询目录，参数为 {}。传入 {"algorithm":"buffer"} 可查看完整参数。目录中的 command 对应 gp_geo_spatial_execute 或 gp_geo_spatial_raster。

用 gp_geo_spatial_execute 生成缓冲区。

```json
{"algorithm":"buffer","input":{"path":"D:\\GIS\\data.gdb","layer":"观测点","ids":[1,2]},"distance":500,"unit":"米","output_name":"观测点缓冲区"}
```

每次调用返回 job_id。使用 geopreviewer_plugin_job 查询，等待 status 为 succeeded，读取 result 和 result_id。

```json
{"action":"result","job_id":"替换为本次任务 ID"}
```

继续调用 gp_geo_spatial_execute。叠加分析的第二个结果可使用 overlay_result。

```json
{"algorithm":"dissolve","input_result":"替换为缓冲区的 result_id"}
```

用 gp_geo_spatial_raster 计算起伏度。

```json
{"algorithm":"relief","input":{"path":"D:\\GIS\\dem.tif"},"band":1,"size":3}
```

桌面和 MCP 会话独立。MCP 的 result.path 和结果句柄只在当前会话有效，释放任务或结束会话前应复制所需文件。

## 方法与规模

- [矢量工具与真实地块示例](VECTOR.md) 覆盖 61 个工具。检查输入坐标系、几何有效性与面积单位。
- 空间统计按要素质心计算。莫兰指数采用去除自身的有向 k 近邻行标准化权重，未执行显著性置换检验。热点 Gi* 包含自身，给出正态近似双侧概率。K 均值按平面位置聚类。
- 密度和插值需要投影坐标。密度按平方图层单位计算。IDW 最多取最近 12 点。自然邻域使用 Sibson 面积权重，凸包边界线性插值，凸包外无值，限 3 至 3000 个点和 5 万像元。普通克里金使用指数协方差和用户指定的尺度，限 512 点。
- 常规整幅计算上限为 800 万像元。输入需北向上、无旋转。双栅格运算要求坐标系、范围和网格一致。分区统计按像元中心取值。坡度以度表示，水平和高程需使用一致单位，平地坡向为 -1。
- 水文分析上限为 200 万像元。采用优先队列填洼和 D8 流向，东向为 1，顺时针依次为 2、4、8、16、32、64、128，出口为 0。汇流量包含当前像元，河网输出为栅格。裁剪范围与无数据区会影响流域边界。

## 基于示例开发

在源码目录运行下列命令。构建机需要 Python 3.11 或以上及 pip。构建脚本按 requirements.txt 下载 Windows x64 二进制依赖，也可用 --vendor 指定已经准备好的依赖目录。输出路径必须尚未存在。

```powershell
python -B -X utf8 build.py --host 'D:\GeoPreviewer\app\GeoPreviewer.Mcp.exe' --output '.\SpatialAnalysis-1.1.1.gpplugin'
```

在 make_catalog.py 或 manifest.py 中定义参数，注册对应算法，再由 build.py 生成清单、工具箱和 Worker 目录并调用宿主 pack、validate。派生插件应替换清单 ID、名称、作者及版本。通用协议见 SDK 的 toolbox 主题。test_vector.py 与 test_raster.py 在依赖可导入的环境运行，test_pipeline.py 接收测试 GDB 和输出目录，test_mcp.py 接收发布版 app 目录、插件包、测试 GDB 与可信摘要，测试端需 Pillow。

## 独立验证

在 Windows x64 的 Python 3.14 虚拟环境中运行。以下两项测试使用临时生成的数据，无需主程序源码或用户数据。

```powershell
python -m pip install -r requirements.txt
python test_compat.py
python test_vector.py
python test_raster.py
```

真实数据和 MCP 集成测试需要本地提供对应的 GDB 样本、已构建的插件及兼容版本的 GeoPreviewer。仓库不包含这些文件。MCP 测试由标准库客户端驱动，需另装 Pillow 生成 GeoTIFF。测试会复制宿主到临时目录并启用摘要匹配的插件，测试结束时清理。

```powershell
python -m pip install Pillow
python test_mcp.py $app $package $gdb $digest
```

`$app` 为宿主 app 目录，`$package` 为 gpplugin 文件，`$gdb` 为含测试图层的成果矢量数据.gdb，`$digest` 为独立核对过的插件内容摘要。可追加经纬度建点示例包路径及其内容摘要，联合验证两个插件。

## 发布到扩展超市

[marketplace.json](marketplace.json) 提供分类、标签、[图标](assets/NOTICE.md)和截图。扩展超市从 README 读取详情，插件 ID 和版本来自 `plugin.json`。

每个版本使用独立的输出目录。生成或取得已验证的插件包后，在仓库根目录执行以下命令。

```powershell
python -B -X utf8 release.py --host 'D:\GeoPreviewer\app\GeoPreviewer.Mcp.exe' --package '.\dist\1.1.1\SpatialAnalysis-1.1.1.gpplugin'
```

命令校验插件和基础面板，在插件包旁生成 `release.json` 和 `SHA256SUMS`，保留原包及内容摘要。发布时将三个文件一同附加到 `v1.1.1` 的 Release。旧版 GeoPreviewer 仍可单独安装 `.gpplugin`。
