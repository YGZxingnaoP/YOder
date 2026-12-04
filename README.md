# YOder - AI 编程助手

<p align="center">
  <img src="icon.png" alt="YOder Icon" width="200" height="200" />
</p>

<p align="center">
  <b>基于多轮 Tool Calls 的多模型 AI 编程助手</b><br/>
  支持 Google Gemini / 阿里通义(Qwen) / DeepSeek / 智谱(GLM) / Kimi
</p>

---

## 📖 简介

YOder 是一款**桌面版 AI 编程助手**，采用「Python FastAPI 后端 + WebGL 前端 + pywebview 桌面壳」架构。
它不仅能像普通聊天机器人一样对话，更能**自主调用工具**完成编程任务：读文件、写代码、搜索网页、执行命令，全程可视化展示思考过程与任务进度。

- 🎨 **动态 WebGL 背景** + 自定义壁纸，颜值在线
- 🔧 **13 个内置工具**，AI 可自主调用完成任务
- 🧠 **TODOLIST 驱动模式**：AI 自主拆解任务、逐步执行、实时更新进度
- ⛓ **旧版思维链模式**：四阶段长文/代码生成管线
- 🔄 **多模型适配**：一个界面切换五大 AI 平台，模型名自由填写（不维护模型名单）
- 💾 **记忆系统**：AI 概括历史对话，后续对话自动注入上下文
- 📁 **文件系统访问**：加载文件夹，AI 可直接读写项目代码；附件以卡片展示
- 💬 **对话级系统提示词**：单对话绑定自定义指令，独立生效
- 🛡 **风险确认**：删除/下载/安装/系统修改等操作弹窗说明影响，危险关键字高亮

### 界面预览

<p align="center">
  <img src="wallpapers/1.png" alt="YOder 壁纸预览" width="800" />
</p>

## 🏗 项目架构

```
YOder/
├── func/                    # Python 后端源码
│   ├── api/                 # FastAPI 路由层
│   │   ├── main.py          #   App 入口（挂载路由/静态资源/健康检查）
│   │   ├── chat_routes.py   #   对话核心（标准模式 + 思维链桥接）
│   │   ├── chat_mgmt.py     #   对话管理（增删改查/轮次/文件/TODOLIST）
│   │   ├── config_routes.py #   全局配置 + /api/platforms
│   │   ├── memory_routes.py #   记忆系统
│   │   ├── tools_routes.py  #   工具开关
│   │   ├── browser_routes.py#   浏览器/文件系统访问
│   │   └── wallpaper_routes.py # 壁纸管理
│   ├── agent/               # Agent 模式
│   │   ├── goal_executor.py #   TODOLIST 驱动执行器（确认门控/工具循环）
│   │   ├── context.py       #   历史裁剪与工具配对修复
│   │   ├── prompts.py       #   Windows 11 / 工作流系统提示词
│   │   └── agent_worker.py  #   脚本用同步包装
│   ├── chainmode/           # 旧版思维链四阶段管线
│   ├── chatbot/             # 多模型适配层
│   │   ├── platforms.py     #   平台/模型/接口地址（单一事实来源）
│   │   ├── gemini_port.py   #   Gemini 原生 GenerateContent 适配
│   │   ├── openai_compat_port.py # OpenAI 兼容流式 Tool Calls 共享实现
│   │   ├── *_tools_port.py  #   各平台差异
│   │   └── memory_manager.py#   记忆概括
│   ├── tools/               # 工具系统
│   │   ├── registry.py      #   工具注册中心
│   │   ├── executor.py      #   工具执行器
│   │   ├── runtime.py       #   进程/停止/确认/会话内信任
│   │   ├── risk.py          #   确认弹窗风险评估与高亮
│   │   └── builtin/         #   13 个内置工具
│   └── files_reader/        # 文件读取/Token 计算
├── frontend/                # 前端源码（Vite + Vanilla JS）
│   └── src/
│       ├── main.js          #   应用入口
│       ├── managers/        #   Chat/Config/UI 管理器
│       ├── managers/uiMixins/confirm.js # 风险确认弹窗
│       └── webgl/           #   WebGL 动态背景
├── config/                  # 运行时配置（不提交 git）
│   ├── info.json            #   API Key 与全局参数
│   └── tools.json           #   工具开关状态
├── records/                 # 对话记录（每个会话一个文件夹）
├── wallpapers/              # 壁纸图片与状态
├── tests/                   # 后端测试
├── build.bat                # 一键打包脚本（PyInstaller）
├── start_api.bat            # 源码模式启动脚本
└── requirements.txt         # Python 依赖
```

## ⚙️ 两种使用方式

### 方式一：直接使用打包版（推荐普通用户）

进入 `dist/` 目录，双击 `start.bat` 或 `YOder.exe` 即可启动，无需安装 Python / Node.js。

### 方式二：源码运行（开发者）

```bash
# 1. 安装依赖（Python 3.10+）
pip install -r requirements.txt

# 2. 启动后端服务
start_api.bat
# 或手动执行：
python -m uvicorn func.api.main:app --host 0.0.0.0 --port 8000 --reload

# 3. 浏览器访问
http://localhost:8000
```

> 前端开发模式（需 Node.js）：进入 `frontend/` 后执行 `npm install && npm run dev`。

## 🧪 运行环境与已验证版本

以下为本项目开发机（Windows 11，2026-12-01）实测环境。**白名单表示“允许执行”，
不代表该工具已安装**；缺失的工具需要自行安装。

| 组件 | 本机版本 | 说明 |
|------|----------|------|
| Windows | 10.0.26300.9974 | Windows 11 |
| PowerShell | **5.1.26100.9818（Desktop）** | 本机未安装 `pwsh`，工具自动回退到 Windows PowerShell 5.1 |
| PowerShell 7+ | 未安装 | 如安装 `pwsh.exe`，工具会优先使用；语法按 5.1/7+ 公共子集编写 |
| Python | 3.11.9（`env\python.exe`，PATH 中也是 3.11.9） | 代码要求 3.10+；本机无 `py` 启动器 |
| Node.js / npm | 24.17.0 / 11.13.0 | Vite 5 要求 Node 18+ |
| Git | 2.34.1 | 白名单内 |
| FFmpeg / ffprobe | 8.0 | 白名单内；编码输出前会确认 |
| Java | 25.0.4 | `java -jar` 属于执行代码，会确认 |
| 未安装 | gcc/g++/clang/cl/make/cmake/ninja/go/rustc/cargo/.NET SDK | 白名单支持这些命令，但需先安装对应工具链 |
| Edge / WebDriver | Edge 158.0.4370.45 / 驱动 158.0.4370.45 | 当前匹配；Edge 自动更新后需重新替换驱动 |

> PowerShell 版本判断逻辑：优先 `pwsh.exe`（7+），找不到则 `powershell.exe`（5.1）。
> 命令输出会注明实际使用的版本，例如 `PowerShell: powershell.exe 5.1.26100.9818 (Desktop)`。
> 系统提示词也会注入该版本；5.1 下工具会在执行前拦截 `&&`、`||`、`??`、`-Parallel`、
> `-AsHashtable`、`$PSStyle` 等 7+ 语法，并给出 `;` 分隔等改写提示，避免 AI 反复撞解析错误。
>
> Edge 驱动下载：在「网页分析设置」点击“检测浏览器环境”，按提示下载匹配版本；
> 或直接访问 `https://msedgedriver.microsoft.com/<Edge版本>/edgedriver_win64.zip`。
> 将解压出的 `msedgedriver.exe` 放到项目根目录或 PATH。

## 🔑 首次使用配置

1. 启动 YOder 后，点击底部工具栏的 **⚙ 全局设置**
2. 在「平台」下拉框选择 AI 服务商：**Google Gemini / 阿里 / DeepSeek / 智谱 / Kimi**
3. 填入对应平台的 **API Key**（在各自官网申请）
4. 选择平台，模型名自由填写（留空则使用平台默认回退模型），调节参数，点击保存
5. 在输入框输入消息即可开始对话

> 💡 程序**不维护模型支持列表**：模型更新很快，任何名单都会过期；模型名以平台文档为准。
> 各平台仅保留一个“空值回退默认模型”，随时可以在设置里覆盖。

## 🟦 Google Gemini 接入

Google 平台默认使用 **Gemini 原生 API**（`generateContent` / `streamGenerateContent`，v1beta），
并按 Gemini 4 的行为做了完整适配：

- **模型**：不枚举模型 ID，直接在设置里填写当前 API 提供的模型名；留空才使用
  `gemini-4-argon` 作为回退。模型更新后无需改代码。
- **视觉输入**：图片以多模态块发送（Gemini 用 `inlineData`，OpenAI 兼容平台用
  `image_url`）；**不按模型名单判断视觉能力**，只有 API 明确返回“不支持图片/视觉”
  时才自动回退为文本，并在聊天中提示。
- **思考档位**：把界面的 low / medium / high 映射到 `thinkingConfig.thinkingLevel`。
- **函数调用**：原生 `functionCall` ↔ OpenAI 风格 `tool_calls` 双向转换，
  并完整保留 `thoughtSignature`——Gemini 4/3 在函数调用轮**强制要求**回传签名，
  否则会 400。历史里来自其它平台的工具调用会自动使用官方占位签名跳过校验。
- **流式思考**：`includeThoughts` 打开时，思考摘要通过 `\x01` 通道实时展示。
- **长输出**：支持 `continuationToken` 续写（最多 16 跳），处理 Gemini 4 的 64K 单跳限制。
- **采样参数**：Gemini 4 / 3.6+ 会忽略 `temperature`，程序自动不再发送，避免无意义告警。

如果你想继续使用旧的 OpenAI 兼容接入：在全局设置里把 **Google 接口模式** 切到
“OpenAI 兼容端点”（`https://generativelanguage.googleapis.com/v1beta/openai/`）。
旧版思维链模式（chainmode）依赖 OpenAI SDK，会自动走该兼容端点。

> 官方文档：<https://aistudio.google.com/docs>

## 🧰 核心功能

### 1. 多轮工具调用（标准模式）

```
用户提问 → AI 思考 → 调用工具 → 获取结果 → AI 继续思考
                                    ↓
                            继续调用工具（无轮次限制）
                                    ↓
                              输出最终回复
```

AI 的思考过程（reasoning/thinking）以**可折叠面板**形式实时展示。
工具调用轮次**不设上限**，由 AI 自行判断何时结束（用户可随时点击停止按钮中断）。

### 2. Agent 模式（TODOLIST 驱动）

开启后 AI 自主拆解任务：

1. AI 分析用户意图，创建 TODOLIST 任务列表
2. 逐步执行任务，实时更新状态（待办 → 进行中 → 完成）
3. 每完成一步可调用工具验证结果
4. 前端实时渲染任务进度；切换对话后任务进度仍保留

### 3. 旧版思维链模式

面向长文/代码生成的**四阶段管线**：框架构建 → 逐任务填充 → 内容审查（最多 6 次） → 最终输出。
为避免上下文膨胀，只自动收集工作区根目录的少量文本文件，更深层文件由阶段任务按需读取。

### 4. 记忆系统

- **记忆概括**：手动触发 AI 概括历史对话，**后续对话会真正注入系统提示词**
- **单轮删除**：可删除对话中的某一轮（user + assistant + tool 消息），记忆标记自动调整
- **对话持久化**：对话记录、模型配置、壁纸选择均独立存储

### 5. 文件系统访问

在右侧栏「文件列表」中加载文件夹路径，AI 即可读写该目录下的文件；也可通过 📎 附件按钮直接上传文件参与对话。
上传的文件在聊天中以**卡片形式**展示，点击卡片可在浮窗中查看文件完整内容；图片会作为视觉输入发送
（Gemini `inlineData` / OpenAI 兼容平台 `image_url`），不支持视觉的模型会自动回退文本并提示。
图片 base64 不写入 `chat.json`，只保留元数据。

### 6. 对话级系统提示词

在「对话设置」中可为**单个对话**绑定自定义系统提示词。它会放在系统提示词的**最前面**，
并标记为**最高优先级**：与默认角色、Windows 规范、工具指南或工作方式冲突时，以自定义指令为准。
仅对该对话生效；工具的执行权限仍由代码强制，不会被提示词绕过。

### 7. 壁纸系统

隐藏入口：**连续点击发送按钮 5 次**，可设置 WebGL 动态渐变 / 纯黑背景 / 自定义图片壁纸，并调节模糊度与透明度。

### 8. 上下文控制（只给根目录，不塞整棵树）

- 标准模式系统提示词只注入**工作区顶层条目**（最多 30 项，跳过依赖/缓存目录），
  不递归、不读取文件内容；需要深入时由 AI 用 `glob` / `read` / `grep` 按需探索。
- 旧版思维链只收集**根目录**的少量文本文件（最多 50 个、单文件 ≤100KB、跳过二进制/锁文件），
  首轮文件预览限制 20K 字符，框架阶段完整内容限制 60K 字符。
- 避免把 `node_modules`、`env`、完整目录树或大文件一次性塞进上下文。

## 🛠 内置工具（13 个）

| 工具 | 功能 | 说明 |
|------|------|------|
| read | 文件读取 | 白名单扩展名、路径限制 |
| view_image | 查看图片 | 把工作区图片加入视觉上下文；无模型名单 |
| write | 文件写入 | 自动创建目录、直接执行（限制在已加载目录） |
| edit | 精确编辑 | 文本替换、唯一性检查、直接执行（限制在已加载目录） |
| glob | 文件搜索 | `**` 递归匹配 |
| grep | 内容搜索 | 正则表达式 |
| bash | cmd 命令 | 白名单 + 风险分级确认（Windows cmd.exe） |
| powershell | PowerShell 命令 | 黑名单：普通查询/写文件/脚本自动；删除/系统/联网/内联脚本才确认 |
| web_search | 联网搜索 | 必应(Bing CN) 搜索 |
| web_browse | 网页浏览 | trafilatura 正文提取 |
| selenium_browse | 动态网页浏览 | 支持 JS 渲染页面 |
| edge_check | 浏览器检测 | Edge WebDriver 引导 |
| todolist | 任务规划 | AI 自主创建和管理，按对话持久化 |

### 命令白名单（bash / powershell）

`bash` 工具覆盖了 Windows 11 常用命令，主要包括：

- **音视频**：ffmpeg / ffprobe / ffplay / sox / yt-dlp
- **编译构建**：gcc / g++ / clang / cl / make / cmake / ninja / meson /
  msbuild / dotnet / go / rustc / cargo / java / javac / mvn / gradle
- **Python / Node**：python / py / pip / conda / poetry / uv / pytest /
  pyinstaller / node / npm / pnpm / yarn / bun / tsc / vite / webpack
- **Windows 11 系统**：dir / type / findstr / robocopy / xcopy / mklink /
  icacls / takeown / attrib / reg / sc / net / netsh / schtasks / taskkill /
  powercfg / bcdedit / diskpart / sfc / dism / chkdsk / cipher / winget / choco / scoop
- **包管理 / 数据库 / 容器**：winget / choco / scoop / mysql / psql / sqlite3 /
  redis-cli / docker / kubectl / helm
- **网络**：curl / wget / ssh / scp / sftp / ping / tracert / nslookup / netstat

> bash 工具仍保留白名单（不在白名单内会拒绝）；powershell 采用**黑名单**：
> 只有命中危险规则才确认，其余普通命令默认自动执行。

### 权限与确认

工具权限分三档：

- `safe`：自动执行。read / glob / grep / **write / edit** / todolist / 网页工具都属于这一档；
  write / edit 仍受“已加载工作目录”限制和敏感路径黑名单保护，但**不再弹确认框**。
- `moderate`：预留档位，当前没有工具使用。
- `dangerous`：只有命中黑名单的操作才确认，主要是
  bash / powershell 的删除、系统修改、联网下载/安装、内联脚本/嵌套 shell。
- **黑名单模式**：PowerShell 中 `Get-*`、`Test-*`、`git status`、`pip list`、
  `npm run build`、`java -cp ...`、`python script.py`、`Set-Content`、`New-Item`、
  输出重定向、`docker ps`、`kubectl get` 等默认自动执行，不再逐条询问。
  只有 `Remove-Item`、`Stop-Service`、`Set-ExecutionPolicy`、`git clone`、
  `pip install`、`Invoke-WebRequest`、`Invoke-Expression`、`python -c`、`cmd /c` 等
  真正有副作用的命令才弹窗。
- bash 中 `echo > file`、解压、ffmpeg 输出、`npm run build` 等普通文件/构建操作也自动执行；
  `convert C: /fs:ntfs` 因可能转换磁盘文件系统仍保留确认。

可在「🔧 工具箱」中开关各工具。

确认弹窗会展示：

- **风险类别**：删除 / 联网 / 安装依赖 / 修改系统 / 执行代码
- **逐项影响**：删哪个路径、是否递归、是否强制、是否会覆盖
- **命令高亮**：`del`、`rm`、`format`、`Remove-Item` 等危险词红色高亮，危险开关橙色高亮
- **影响路径**：提取出的目标路径 / URL
- **记住选择**：shell 命令只能记住**完全相同的那一条命令**（不会放行后续其他命令），
  其它工具可按“本对话信任该工具”记住；默认不勾选

硬性拒绝（不弹窗）：`format`、`mkfs`、`dd`、`fdisk`、磁盘 `clean`、删除系统盘根目录、
fork bomb、删除引导项 / 卷影副本等不可逆操作。

## 🪟 Windows 11 专项优化

- 执行前 `chcp 65001`，注入 `PYTHONUTF8 / PYTHONIOENCODING`，输出按 UTF-8 → GB18030 回退解码
- 通过 `cmd /c` 执行完整命令字符串（保留命令内引号/管道语义），并对编码与输出做兼容处理
- PowerShell 自动选择 7+（pwsh）或 5.1（powershell.exe），并在输出中标注实际版本；
  5.1 的 `&&` 不支持、`curl` 别名等坑会给出提示
- 退出码 9009 / “不是内部或外部命令”给出 PATH、App Execution Alias、`winget install` 提示
- 文件被占用、权限不足、路径引号、PowerShell 执行策略、`curl` 别名等常见坑给出针对性提示
- 超时后按进程树 `taskkill`，避免残留子进程
- 系统提示词内置 cmd / PowerShell 语法选择、Python 别名、MSVC/MinGW 工具链、ffmpeg 路径与覆盖等规范

## 🔧 打包发布

```bash
build.bat
```

脚本会自动完成：配置嵌入式 Python → 安装依赖 → 构建前端 → PyInstaller 打包为单文件 exe，输出到 `dist/` 目录。

## 🧪 测试

```bash
pip install -r requirements-dev.txt
python -m pytest tests/
```

测试覆盖：Gemini 原生协议（请求体/流式/函数调用签名/续写/错误）、平台与模型解析、
命令确认分类与硬拦截、风险高亮、上下文裁剪与工具配对修复、`/api/chat` 完整历史落盘、
以及 bash / powershell 确认链路。

## 📄 面向用户教程

👉 完整的使用教程见 [USER_GUIDE.md](USER_GUIDE.md)

## 📝 License

本项目仅供学习交流使用，请遵守各 AI 平台的服务条款。
