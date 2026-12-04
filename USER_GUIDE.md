# YOder 使用教程

## 0. 环境与已验证版本

本机实测（Windows 11，2026-12-01）：

- **PowerShell 5.1.26100.9818（Desktop）**；未安装 `pwsh`（PowerShell 7+）。
  程序会优先找 `pwsh.exe`，找不到就用 5.1，并在命令结果里标注实际版本。
- **Python 3.11.9**（项目内 `env\python.exe`，PATH 中另一个 3.11.9）；无 `py` 启动器。
- **Node.js 24.17.0 / npm 11.13.0**；Vite 5 要求 Node 18+。
- Git 2.34.1、FFmpeg 8.0、Java 25.0.4 已安装。
- gcc/g++/clang/cl/make/cmake/ninja/go/rustc/cargo/.NET SDK **未安装**；
  白名单支持这些命令，但需要先自行安装工具链。
- Edge 158.0.4370.45，`msedgedriver.exe` 已替换为同版本 158（Edge 自动更新后需重新替换）。

> PowerShell 工具按 5.1 与 7+ 的公共语法编写；5.1 不支持 `&&`，7+ 才支持。
> 系统提示词会注入实际版本；5.1 下 `&&`、`||`、`??`、`-Parallel` 等 7+ 语法会在执行前
> 被拦截并提示改写，避免 AI 反复重试。

## 1. 启动

- **打包版**：进入 `dist/`，双击 `start.bat` 或 `YOder.exe`。
- **源码版**：在项目根目录执行 `start_api.bat`，浏览器打开 <http://localhost:8000>。
  前端开发：`cd frontend && npm install && npm run dev`。

## 2. 配置模型

点击底部 **⚙ 全局设置**：

1. 选择平台：Google Gemini / 阿里通义 / DeepSeek / 智谱 GLM / Kimi。
2. 填写对应 API Key（切换平台时只会高亮当前平台的输入框，其它 Key 会保留）。
3. 模型名**自由填写**（以平台当前文档为准）；留空则使用该平台的默认回退模型。
   程序不维护模型名单，也不会按模型名判断是否支持视觉。
4. 设置 Max Tokens、Temperature、思考深度。
5. Google 平台可选择 **接口模式**：
   - 原生 Gemini API（推荐）：支持 thinking、函数调用签名、长输出续写；
   - OpenAI 兼容端点：兼容旧接入方式。
6. 保存。

图片附件会以多模态方式发送；如果当前模型/接口不支持视觉，会自动回退为文本模式并在聊天中提示。

> 如果保存后仍报 Key 无效：确认 Key 属于所选平台（Google Key 通常以 `AIza` 开头），
> 且对应 API 已在 Google AI Studio 开通。

## 3. 开始对话

- 在输入框输入需求，Enter 发送，Shift+Enter 换行。
- **⚙ 全局设置**：平台 / Key / 模型 / 参数。
- **💬 对话设置**：记忆轮数、工具开关、对话级系统提示词、是否绑定独立模型。

> 对话自定义提示词位于系统提示词**最前面**，并声明为**最高优先级**；与默认规则冲突时以它为准。
> 它是模型指令层级的最高优先级；工具执行权限（删除/系统修改等确认）仍由程序代码强制，不会被提示词绕过。
- **🔍 联网搜索设置** / **🌐 网页分析设置**：搜索与浏览器检测。
- **🔧 工具箱**：按工具开关；关闭后 AI 看不到该工具。
- **⛓ 旧版思维链**：四阶段长文/代码生成（使用 OpenAI 兼容协议）。

## 4. 工具调用与权限

AI 执行工具时，右侧「工具记录」会实时更新，点击卡片可查看参数与输出。

- **read / glob / grep / view_image / write / edit / todolist / 网页工具**：直接执行，不弹确认框。
  write / edit 仍只能操作“已加载文件夹”内的文件，并禁止 `config/`、`.env`、`.git/` 等敏感路径。
- **bash / powershell**：采用**黑名单**，默认自动执行；只有删除、下载/安装、系统修改、
  内联脚本（`python -c`、`cmd /c` 等）才弹确认框。
  PowerShell 的 `Set-Content`、`New-Item`、`Copy-Item`、输出重定向、
  普通脚本（`python script.py`、`java -cp ...`）和构建命令（`npm run build`）都直接执行。

高风险操作触发确认时，会显示：

- 红色徽标 = 高风险（删除、系统修改、磁盘操作）
- 黄色 = 需注意（下载、安装、执行代码）
- 蓝色 = 一般操作
- 命令中的 `del`、`rm`、`format`、`Remove-Item` 等会红色高亮；`/s`、`-Force` 等危险开关橙色高亮
- 弹窗列出具体影响路径与操作说明
- **默认焦点在“拒绝”上**，按 Esc 取消；需要允许时请手动点击按钮
- “记住”默认不勾选；shell 工具只能记住完全相同的这一条命令

危险操作被拒绝后，AI 会收到拒绝原因，并应改用更安全的方式，而不是反复请求。

### 硬性拦截

以下操作不会执行，也不提供确认：`format`、`mkfs`、`dd`、`fdisk`、磁盘 `clean`、
删除系统盘根目录、fork bomb、删除引导项/卷影副本等。

## 5. 文件与附件

右侧「文件列表」输入文件夹路径 → 加载文件夹。加载成功后，AI 的 bash/powershell
默认工作目录会切到该文件夹，文件工具也被限制在其中。

AI 的系统提示词只包含**工作区顶层条目**（最多 30 项），不会把完整目录树塞进上下文；
需要深入时它会用 `glob` / `read` / `grep` 按需查看。

附件按钮 📎 可一次选多个文件，发送后以卡片展示。二进制/超大文件只记录文件名，
不会把乱码塞进上下文。

图片（png/jpg/jpeg/gif/webp/bmp/ico）会转成多模态输入：Gemini 用 `inlineData`，
OpenAI 兼容平台用 `image_url`。程序**不按模型名单判断视觉能力**；如果 API 明确返回
“不支持图片/视觉”，会自动去掉图片并用文本重试一次，聊天里会提示已回退文本模式。
图片 base64 不写入 `chat.json`，只保存文件名/类型等元数据，避免历史文件膨胀。

Agent 在工作过程中也可以主动调用 `view_image` 查看工作区里的截图、设计稿、图表或
报错截图；`read` 只读文本，图片需要走 `view_image`。

## 6. TODOLIST 与记忆

- 复杂任务会让 AI 先建任务列表，顶部面板实时显示进度；切换对话后仍保留。
- 「记忆概括」面板：开启后点击“开始概括”，会把较早对话压缩成摘要；
  之后的新消息会自动注入摘要作为上下文。
- 单轮对话右上角的 ✕ 可删除该轮（含工具消息），记忆标记会同步调整。

## 7. Windows 11 常见问题

| 现象 | 处理 |
|------|------|
| `python` 弹出 Microsoft Store | 关闭“应用执行别名”里的 python.exe/py.exe，或改用 `env\python.exe` |
| `py` 不是命令 | 本机未装 Python Launcher；直接用 `python` 或 `env\python.exe` |
| `'xxx' 不是内部或外部命令` | `where xxx` 检查 PATH；用 `winget install <包名>` 安装 |
| 中文输出乱码 | 工具已强制 UTF-8；旧程序可自行 `chcp 65001` |
| PowerShell 报“禁止运行脚本” | 用内联命令，或管理员设置 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| PowerShell 报 `&&` 语法错误 | 当前是 5.1；改用 `;` 分隔，或安装 PowerShell 7+ |
| `curl` 行为不像 curl | PowerShell 里 `curl` 是 Invoke-WebRequest 别名，改用 `curl.exe` |
| 找不到 `cl.exe` | 在 “x64 Native Tools Command Prompt” 中运行，或先 `where cl` 检查 |
| `dotnet build` 报 No .NET SDKs | 安装 .NET SDK（`dotnet --list-sdks` 确认），仅有 Runtime 不够 |
| CMake 生成失败 | 生成器要与工具链匹配：MinGW 用 `-G "MinGW Makefiles"`，VS 用 `-G "Visual Studio 17 2022" -A x64` |
| Selenium 报 driver 版本不匹配 | Edge 158 需要 `msedgedriver.exe` 158；在网页分析设置里检测并替换 |
| 文件被占用 | 关闭占用进程后重试；需要管理员权限的操作 AI 无法自动提权 |

## 8. 数据位置

| 路径 | 内容 |
|------|------|
| `config/info.json` | 平台、模型、API Key、参数 |
| `config/tools.json` | 工具开关 |
| `records/<chat_id>/chat.json` | 对话历史（完整，不因上下文裁剪丢失） |
| `records/<chat_id>/model.json` | 对话级模型/系统提示词 |
| `records/<chat_id>/memory.json` | 记忆概括 |
| `wallpapers/status.json` | 壁纸状态 |

## 9. 排障

- 页面打不开：确认后端已启动，访问 `http://localhost:8000/api/health`。
- 模型报 401/403：Key 无效、无权限、余额不足或地区限制。
- 模型报 400 且提到 `thought_signature`：通常是旧对话混入了其它平台的工具调用；
  新开对话或重试（程序会自动补占位签名）。
- 对话一直“生成中”：点击停止；确认弹窗超时（默认 10 分钟）会自动拒绝。
- 前端改动不生效：`cd frontend && npm run build` 后刷新。
