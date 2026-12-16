# Local Core 重构方案

**状态**　批次 1～5 的代码迁移已完成。设计时的代码基线为 `main@1c855c532123`。

建议保留当前 Python 标准库 HTTP 服务和文件型项目格式，让 HTTP 收发、Studio 展示数据和角色制作流程各有归属。先迁移没有写入副作用的项目详情接口，再沿实际工作流逐个迁移写操作。Web 和 CLI 从同一处调用已经证明语义相同的操作，各自保留公开接口和执行策略。

## 1. 现在哪里最难改

| 代码位置 | 现状 | 对维护的影响 |
| --- | --- | --- |
| `server/web_server.py` 的 `StudioHandler` | 文件共 5,326 行，类内有 94 个方法。仅 `do_POST` 的项目子路由表就有 39 项，此外还有全局设置、项目创建、GET 和文件下载 | 改一个制作步骤，需要从路由追到同一类里的参数处理、磁盘操作、外部调用和响应拼装。单纯移动路由表只能解决查找入口的问题。 |
| `_handle_project_get`、`_build_*_payload` | 项目详情同时拼装 manifest、工作目录 JSON、未登记的候选、预览和设置。提交、同步、发布等写操作也会返回其中一部分 | 一处调整 VRM 文件优先级，需要同时验证页面初次加载和操作后的即时预览。 |
| `_handle_generate_image`、`_handle_sync_job` | 两个方法分别有 342、349 行。前者处理手动、同步生图和异步下单。后者处理查询、阶段专用下载、资产登记和页面刷新 | 加一种产物格式时，需要分清哪些代码决定远端参数、哪些代码决定本地槽位和修订号。 |
| `server/cli.py` 与 `server/release_service.py` | CLI 自己实现任务提交、查询和下载。CLI 和 Web 的正式导出已经共用 `run_release_export` | 可以沿用发布服务的调用方式，但需先核对两端的默认模型、参数优先级和返回值。 |

Web 前端已按参考图、候选、分组、材质及 VRM 流程组织控制器。`web/app.js` 持有当前项目和修订号，控制器同时消费项目详情与写操作的响应。HTTP 和 `python3 -m server.cli` 共享服务层。`mcp/history_stdio.py` 通过同一服务提供定稿历史操作。[Web 入口](../web/app.js) · [CLI](../server/cli.py) · [MCP 说明](../mcp/README.md)

## 2. 模块边界与依赖方向

| 建议位置 | 负责的决定 |
| --- | --- |
| `server/web_server.py` | 保留启动命令、参数与默认值，装配每个服务实例的 store、Blender 配置和锁，对外保留 `StudioHandler`、`ReusableThreadingServer` 的导入路径和现有构造方式。 |
| `server/http_api/handler.py`、`routes.py` | 继续使用 `BaseHTTPRequestHandler`。解析方法、路径、查询串和请求体，维护显式路由表，并按端点限制请求体大小、映射状态码、发送 JSON 或文件。端点参数与响应的转换集中放在这里。`http_api/` 以这两个模块和 `project_views.py` 为限，加上 `__init__.py` 共四个文件。 |
| `server/http_api/project_views.py` | 用 manifest 和文件系统构造 Studio 的 JSON 与文件 URL。项目详情调用完整构造函数。写操作只调用所需的字段构造函数，如 `files` 或 `stage56_vrm`。需要供制作流程使用的文件查找函数放在对应业务模块，只返回路径或槽位。 |
| `server/services/` | 按 5～7 个主要阶段或能力域组织函数，单文件以 400～800 行为宜。优先把一起修改的操作放在一起。函数接收项目、修订号、该操作的数据和所需依赖，返回已更新的项目、任务、路径或告警。服务负责校验、执行顺序、文件与槽位登记。调用端负责 HTTP 状态码、URL 和 CLI 输出。 |
| `server/project_store.py`、`settings_store.py`、`providers/` | 继续由现有模块管理清单/账本、配置/凭据、供应商通信。生产代码的外部请求、上传、下载和密钥读取都留在 Local Core。Web 与 CLI 的客户端构造参数按各自入口传递，便于测试替换。 |
| `server/blender_runner.py`、`server/release_service.py` | runner 封装可执行文件和子进程命令的执行，返回退出码及输出。各工作流决定参数、超时或错误处理和产物校验。正式导出继续由现有服务负责。依赖 `bpy` 的实现保留在独立的 `blender/` 进程内。 |

依赖方向为 **HTTP / CLI → 制作服务 → Store、供应商客户端或 Blender 子进程**。HTTP 的展示函数可以读取阶段数据，制作服务可直接在临时项目上调用。启动时注入具体依赖。简单端点可直接调用已有 Store 方法。现有两把锁由同一 HTTP 服务实例的所有请求共享，设置中心修改有效 Blender 路径后，下一次子进程调用应读取新值。

### 制作操作归属

下表的文件名是建议落点，按迁移批次创建。短小的 Agent 任务包构造函数与相应阶段放在一起，便于一起评审提示词、文件路径和登记命令。

| 现有入口或操作 | 建议归属 |
| --- | --- |
| 项目创建/列举/详情、`assets/upload`、`provider`、全局设置及密钥文件 | HTTP 项目与设置端点调用现有两个 Store。HTTP 处理通用上传的解码和临时文件，调用现有 `ProjectStore.register_asset` 登记。 |
| `ref-*`、`profile*`、`view-prefs`、`images/mirror`、`images/generate` | `services/references.py` 管参考图、特征档案、审校和生图流程，包括预览、手动任务包和各生图渠道。 |
| `candidates/*`、`groups`、`parts/*` | `services/candidates.py` 管编号、导入、选择、删除、四视图导出内容。`services/parts.py` 管分割、纹理/材质/物理分组和分组 GLB 导出。 |
| `textures/*`、`material-styles`、`materials/reapply`、`assemble`、`proportion/*` 及 `proportion` | 阶段 4 先集中在 `services/materials_and_assembly.py`，负责 UV、贴图、材质设置与重应用、组装、比例和头颈修复任务包。模块明显过大时再按实际调用关系拆分。 |
| `rig/*`、`expressions/*`、`release-meta`、`export-release` | `services/rigging.py` 管骨架输入、绑定、权重和 SpringBone 子进程。`services/expressions.py` 管表情构建及多文件发布。元信息草稿与正式发布沿用 `release_service.py`，各用自己的校验规则。 |
| `jobs/submit`、`jobs/sync` 及对应 CLI 命令 | `services/jobs.py` 封装已确认的异步下单、任务 ID 提取、查询与账本更新。同一模块按任务阶段处理同步、下载、登记和写回。仅在文件明显过长（如超过 800 行）时，再评估单独提取同步逻辑。 |

以候选任务为例，Web 的 `jobs/sync` 读取 `auto_download`（默认开启），交给同步服务，最后补回 `candidates`、`files` 等展示字段。CLI 的 `job-sync` 只查状态并更新账本，输出 `job` 和 `raw_response`。`job-wait-download` 才轮询并下载到用户指定的槽位，还可登记 UV 图。三条路径都可复用远端查询。两条下载路径还可共用 FBX/GLB 文件识别函数，其回退顺序依次是文件头、URL 后缀和任务的 `quad` 参数。提交端也有差异，例如通用 Tripo 多视图下单时，Web 用顶层 `model` 覆盖 `params.model`，CLI 用 `setdefault` 保留调用者传入的值。参数合并应在各自入口完成。

## 3. 必须用现状验证的行为

| 边界 | 兼容依据与验证重点 |
| --- | --- |
| HTTP 与前端 | 保留现有方法/路径、URL 解码、静态资源白名单、JSON 字段和端点各自的错误正文。普通请求体默认上限为 40 MiB，候选批量上传、分割件上传、阶段 4 上传、绑骨 FBX 上传为 120 MiB。四视图 ZIP 的文件名、成员顺序、下载头及项目文件的 MIME、目录边界和缓存头均可直接比较。 |
| 文件型旧项目 | 用同一份 `schema_version: 1` 项目验证登记槽位、仅磁盘存在的候选/参考图、缺少阶段 JSON 时的缺省值，以及分组和用户自定义槽位。预览在正式 VRM、标准预览和已登记预览中按 `st_mtime_ns` 选择，时间相同时按上述顺序取第一个。 |
| 修订号与冲突 | 逐步比对读取、校验、写文件和登记的顺序，以及成功或冲突时的修订号。链式登记按原语义传递 revision。`ref-review` 登记资产时推进 revision，`release-meta` 和 `material-styles` 只写草稿。仓库规范要求清单写入携带 `expected_revision`，当前部分入口接受省略。新调用显式传递已读取的版本，现有入口如需收紧公开参数，另行评审其兼容影响。 |
| 下单、恢复与配置 | 核对预览中现有的供应商、接口/模型、输入版本、任务数，分别验证预览、确认、手动任务包的调用次数。异步任务取得 `provider_task_id` 后立即登记，恢复按已有 ID 查询。远端受理与本地写账本是两个操作，写入冲突应保留对应端点的失败路径，自动重试不得再次下单。OpenAI 生图先在服务实例锁内登记本地请求，再发请求。结果未知时保留 `unknown` 和请求 ID，其同步端点只读账本。Gemini 返回图像后本地登记，按它的同步流程验证。 |
| Blender 与发布 | 原样保留各调用点的 argv、工作路径、退出码判断、错误详情及产物。Studio 的脚本使用 `--python-exit-code 1`，阶段 7 有自己的命令。移入子目录后仍须从仓库根定位脚本和 CC0 素体，分别比对两套命令。外部绑骨 FBX 用作骨架输入，本地网格、材质和 Shape Keys 随工作 Blend 交付。正式发布复核 revision 后依次登记 VRM、Blend、缩略图、ZIP。 |
| 并发与失败 | 表情的 `.blend` 暂存副本放在原工作文件旁以解析 Blender 的相对路径。其它输出和待发布的清单在项目内暂存。完整性检查通过后，在共享发布锁内复核 revision、替换文件、最后替换 manifest，失败时回滚。验证首建、重建、缺产物、发布时版本冲突，分别比较原文件和旧清单。该锁只覆盖表情发布。`ProjectStore._atomic_write` 提供单个清单文件的原子替换，跨进程的读改写仍可能竞争。 |

**重复同步会再次下载。** 对同一条已登记的 Tripo 单图任务，模拟供应商连续两次返回相同的成功结果。两次 Web 同步均返回 200，下载共执行两次，项目 revision 从 2 到 5 再到 8。当前同步逻辑从新取回的供应商输出检查 `_downloaded_slots`。回归时分别统计下单和下载次数。去除重复下载会改变 revision，应作为独立行为修复评审。

## 4. 分批迁移与回退

每批先在旧入口固定一个可观察结果，再改该入口的调用方向。迁移期允许新旧处理函数共存，同一请求只走一个实现。每批合入后的代码都能独立启动并打开既有项目。

| 批次 | 变更单元 | 合入前验证 |
| --- | --- | --- |
| 0 · 行为基线 | 以已有回归套件为基线。只对少量缺少覆盖的高风险行为补常规 `unittest`，例如 CLI 的 `job-sync` 与 Web 重复同步，安排在相应迁移批次。 | 直接运行现有测试及该批新增用例，使用临时项目和已有替身断言可观察结果。 |
| 1 · 项目详情 | 提取 `_build_files_payload`、参考图/候选/阶段视图与 `_handle_project_get` 的读取逻辑，原处理器委托给展示函数。 | 用少量单测检查空项目、含未登记文件的旧项目和已发布或已登记预览项目的详情结果。原有 HTTP 测试继续验证写端点返回的字段和预览 URL。 |
| 2 · HTTP 边界 | 抽出 HTTP 读写和显式路由表，先迁移设置、项目、静态/项目文件与 ZIP 响应。其余路由由原处理函数承接。 | 逐项核对所有路由覆盖和调用目标。比较未知路径、文件访问、下载头、请求体上限和错误优先级。例如缺失项目在详情 GET 返回 404，在比例调整 POST 返回 400。复查设置保存后的 Blender 路径和管理密钥导入/清理。设置及状态响应只呈现原有的脱敏信息。旧模块导入与启动参数继续可用。 |
| 3 · 本地制作流程 | 先抽资产登记、参考审校、手动候选和分组，再迁移本地材质、组装和比例。首次迁移 Blender 调用时引入 runner 并逐个比对命令。 | 比较新增、删除和修改的文件、槽位、元数据及每一步 revision。检查材质重应用对现有工作文件的处理，Agent 任务包的命令、工作路径与角色视图顺序。 |
| 4 · 供应商与任务 | 先迁出通用提交和查询，再依次迁候选、分割、UV/贴图、绑骨的专用提交及产物下载。再逐个迁移 Tripo 异步生图、Gemini/OpenAI 同步生图和手动任务包。最后让 CLI 复用已验证等价的部分。 | 用模拟客户端记录远端调用的参数、顺序和次数，分别比对 Web 和 CLI 的预览、确认、同步、超时和输出。覆盖历史账本、重复同步，以及 OpenAI 未知结果后的查询。 |
| 5 · VRM 与发布 | 迁移绑骨的本地执行、表情的暂存/发布整体，最后接回现有导出服务。完成全部切换后移除临时委托。 | 模拟失败比较全目录，模拟版本竞争验证回滚。用角色副本做真实 Blender 与浏览器冒烟，检查走路、静止横拖、物理开关/重置、表情重建确认和预览。核对 VRM、Blend、ZIP 的版本与包内文件。 |

每一批可再按表中相邻端点拆成独立提交。出现差异时，回退该批代码即可恢复上一版入口，项目目录无需迁移。各批通过常规测试验收。下单使用供应商替身。已提交的任务继续凭原账本查询。

## 5. 验收与完成条件

设计阶段已在该提交的临时源码副本运行 `python3 -m unittest server.test_store server.test_web_server`，**20 项全部通过**。这覆盖了两个 Store/CLI 测试和 18 个 Web 测试方法，其中包含多阶段 HTTP 场景。真实 Blender、浏览器及最终产物的端到端验收安排在对应迁移批次。

- **按操作选择断言。** 读接口关注状态码、JSON 字段、缺省值和必要响应头。写操作按需核对临时项目中的 revision、账本和文件。CLI 检查参数、退出码及输出。对预览选择等时间敏感行为，在普通测试夹具里显式设置 mtime。
- **沿用既有回归断言。** 以 `server/test_web_server.py` 现有断言和真实 HTTP 请求作为迁移依据。仅在符号迁移导致 `mock.patch` 失效时，最小调整 patch 路径或通过 `ReusableThreadingServer` 注入依赖。批次 1 直接运行原有的 `server/test_store.py` 和 `server/test_web_server.py`，只读视图的新场景放在独立测试文件中。全套测试用 `python3 -m unittest discover -s server -p "test_*.py" -v`。CLI 用例通过模块入口执行。
- **维护性可由改动位置验证。** 入口层中可以从方法与路径定位业务函数。制作服务可在没有 HTTP 服务的临时项目中测试。改预览来源只涉及展示规则，改候选产物登记只涉及候选业务逻辑，改供应商传输只涉及对应适配器。代码评审同时核对依赖方向和有无重复实现。

项目依据见 [MVP 规格](mvp-spec.md) · [许可分层](../LICENSING.md) · [HTTP 入口](../server/web_server.py) · [项目存储](../server/project_store.py) · [发布服务](../server/release_service.py) · [Web 回归测试](../server/test_web_server.py)。
