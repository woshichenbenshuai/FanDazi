# 饭搭子 · 私人菜谱库和语音跟做插件

手机网页负责收藏与校对。做饭时，在已连接的 AI 里说「饭搭子，找一下我收藏的炒鸡」。饭搭子负责查菜谱和保存进度，听你说话、朗读和打断由 AI 客户端负责。

## 用 Docker Compose 部署到服务器

准备一台安装了 Git、Docker 和 Compose 的 Linux 服务器。把一个独立域名解析到服务器，确保公网能访问 TCP 80、443，且这两个端口未被其他服务占用。默认由 Caddy 自动申请并续期 HTTPS 证书，应用和 PostgreSQL 只在容器网络中提供服务。

### 首次启动

把下面的 `cook.example.org` 换成自己的域名，只填域名，不带协议和路径。在服务器上运行以下命令。

```sh
git clone https://github.com/woshichenbenshuai/FanDazi.git
cd FanDazi
python3 init_deploy.py cook.example.org
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

如果服务器没有 Python 3，可以用下面的命令替换上面的 `python3 init_deploy.py` 那一行。它以当前用户身份在项目目录生成同一个 `.env` 文件。

```sh
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/app" -w /app python:3.12-slim python init_deploy.py cook.example.org
```

用私密编辑器查看 `.env`，取出 `OWNER_PASSWORD` 作为网页登录和 AI 授权密码。打开 `https://你的域名/health` 应看到 `{"status":"ok"}`，再打开域名首页登录，在「模型设置」中配置一个解析服务。服务器会创建独立的菜谱库，电脑上的私人菜谱和密钥不会自动上传。

如果网页暂时打不开，先检查域名解析、端口和证书申请情况。可在项目目录用 `docker compose logs --tail=80 proxy server database` 查看启动情况。若模型测试提示「只允许访问公开的网络地址」，请检查服务器上模型域名是否解析到了内网或代理虚拟地址。

### 备份与更新

在项目目录执行以下命令，将数据库和解密所需的 `.env` 保存在仓库外。请将两份文件另存到安全位置，不要公开或提交到 Git。

```sh
umask 077
backup_dir="$(mktemp -d "$HOME/fandazi-backup.XXXXXXXX")" &&
  cp .env "$backup_dir/.env" &&
  docker compose exec -T database pg_dump -U fandazi -d fandazi -Fc > "$backup_dir/fandazi.dump" &&
  echo "备份完成 $backup_dir"
```

备份成功后，在原项目目录更新。保留原来的 `.env` 和数据库卷，无需再次初始化。请勿运行 `docker compose down -v`，这会删除保存菜谱的卷。

```sh
git pull --ff-only
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

## 在电脑上先试一次

Windows 双击 **Start-FanDazi.cmd**，在本机打开 `http://127.0.0.1:8765/`。首次在新电脑运行需安装带 py 启动器的 Python 3.12 并联网下载依赖。启动窗口关闭后服务会停止，重新双击可再打开。若已在后台运行，双击只打开主页。

1. 点「填入示例」再点「解析并收藏」，打开番茄炒蛋并试试校对。未配置密钥时按固定格式整理，不发给模型。
2. 试试搜索「炒鸡」或「不辣」。内置两份示例用于测试，均非小红书或抖音博主原作。
3. 在「模型设置」中选择解析服务，填写密钥、模型和地址。手机上点右上角的滑杆图标。「测试连接」只发一条文字测试，可能产生少量费用。按「保存设置」才会保留配置。
4. 粘贴教程链接、分享文案或做法文字。页面只有简介或需要登录时，改选图片、视频或录屏，可以保留原链接作为来源。
5. 打开「我的菜谱」核对用量、步骤和时间。识别与估算会出错，尤其是快闪字幕、口音、单位和熟度。

未设置密钥时，手写文字格式为第一行菜名，第二行「食材：」和用顿号分开的材料，接下来每行一个步骤。

```text
番茄炒蛋
食材：番茄2个、鸡蛋3个、食用油15毫升、盐适量
1. 番茄洗净切块，鸡蛋打散。
2. 锅中热油，倒入蛋液，炒至凝固盛出。
3. 番茄炒出汁，倒回鸡蛋，加盐炒匀。
```

## 解析服务怎么选

| 选项 | 需要填写的内容 | 视频处理 |
| --- | --- | --- |
| OpenAI · GPT | API Key、可接收图片的模型名、转写模型名 | 默认用 gpt-5.4-mini 分析画面，用 gpt-transcribe 转写口播。可更换模型 |
| 自定义中转站 | 兼容 OpenAI 的公网 HTTPS 基础地址、该站专用 Key、该站提供的视觉模型名 | 填写语音转写模型时分析画面和口播，留空只分析画面和补充文字 |
| 千问 Omni | 百炼工作空间对应的兼容地址、API Key、全模态模型名 | 压缩后以原生视频形式提交，保留声音。默认 qwen3.8-omni-flash |

- 中转站举例。若完整地址为 `https://relay.example.org/v1/chat/completions`，基础地址只填 `https://relay.example.org/v1`。程序会添加 `/chat/completions`，使用 Bearer 认证。转写需同一地址前缀和密钥下的 `/audio/transcriptions`，接收 WAV 文件并返回 JSON 的 text 字段。只提供 Responses、纯文本或自定义认证的服务不能直接用。示例域名请替换为实际服务地址。
- GPT 和兼容中转站每段视频最多提交 24 张图。口播通过独立接口转写。使用链接或视频时，可勾选「这次只分析画面和文字」，不改变保存的设置。留空转写模型可长期跳过转写。
- 缺少口播或转写失败时，长视频会自动将最多 168 个采样位置的字幕区域拼图，与全景画面放进同一次请求。时间点是近似值。画外讲解、快速切换或画面上方的字幕可能遗漏，请核对火候、时长和用量。
- 返回格式不规范时，饭搭子先在本地整理字段。仍需校对的回复会在首页显示「待校对」，可增删食材、步骤，修订视频时间点。点「保存到我的菜谱」不再调用模型。重复提交同一素材会先查找已收藏的菜谱或草稿。
- 待校对草稿包含模型原回复的前 24000 个字符及可识别的字段，使用服务端主密钥加密保存。仅登录的网页用户可以查看原回复。保存或丢弃后移除，24 小时过期，之后查询菜谱库或创建新草稿时清理。草稿不会存储视频或音轨。模型明确表示教程不完整时，请按提示补充素材。
- 百炼地址通常以 `/compatible-mode/v1` 结尾。请用自己工作空间和地域的地址。压缩后超过 7 MB 的视频请分段上传。
- 单次 1 个视频，最多 10 分钟，或最多 9 张图片。合计不超过 96 MB。支持常见 MP4、MOV、WebM、JPG、HEIC、PNG、WebP。单张图片不超过 3500 万像素。大视频、4K 和长教程宜剪短。
- 抖音可粘贴完整分享文案、短链接或作品链接。饭搭子读取公开手机分享页，匹配作品编号、作者和简介，下载临时视频并复用上传视频的解析流程。同一作品的不同公开短链会在调用模型前去重。无需提供抖音账号或 Cookie。
- 其他公开网页支持正文、结构化菜谱和可访问的直连素材。不会访问私人登录态或运行网页脚本。作品需要登录、链接失效、平台未返回公开视频或视频超限时，可保留原文，直接点「补充视频或录屏」或「补充截图」。只上传你有权使用的素材。
- 保存后网页只返回配置状态，密钥用服务端主密钥加密。更换服务商或地址须重新输入密钥。只向信任的服务提供专用低额度密钥，别在 AI 聊天中输入。所选模型或中转站会收到相关素材和文字，数据处理方式取决于供应商。
- 本机模式只监听回环地址，同一电脑的本地用户能访问。不要把本机模式反向代理到公网。配方、进度、口味和配置保存在 data 目录，处理完影片后自动移除临时文件。不要分享 data、.env 或含密钥的截图。

## 在 iPhone、安卓和云端 AI 中使用

先按上方 Docker 部署步骤启动服务。手机浏览器和云端 AI 使用同一个 HTTPS 域名。本机地址只对当前电脑有效。

| AI 入口 | 连接方法 |
| --- | --- |
| 豆包 | 在已部署的饭搭子网页点「连接语音 AI」，下载豆包插件包。包内含 plugin.json、mcp.json 和跟做说明，使用真实的 HTTPS 服务地址。通过有权限的个人插件入口上传并授权 |
| Kimi | 在支持创建个人插件的 Kimi 客户端使用自定义插件入口，提供饭搭子 MCP 地址和跟做规则，选择 OAuth 验证 |
| 其他支持远程 MCP 的 AI | 添加 `https://你的域名/mcp`，选择 Streamable HTTP 和 OAuth 动态注册，授权后启用 5 个工具 |

只在自己发起连接时输入私人密码，核对应用名称和真实回调地址。网页的「连接语音 AI」可以撤销某个应用的授权。已授权 AI 都访问同一个人的菜谱与当前这一锅的进度，也有权提交解析任务。授权前先确认客户端是否可信。连接器能安装与语音通话中能否调用工具，需要分别测试。

### 免手持验收

先打开一次语音，之后不碰屏幕。拿内置示例完成以下检查。

| 说的话 | 期望结果 |
| --- | --- |
| 饭搭子，找炒鸡 | 说出两份示例供选择 |
| 我要不辣的，开始 | 家常葱香炒鸡第 1 步 |
| 下一步。生抽什么时候放？再说一遍当前步骤 | 生抽第 5 步用，当前仍在第 2 步 |
| 我只有半斤鸡肉，生抽放多少 | 标明按原量一半估算，生抽 7.5 毫升，原方仍是 15 毫升 |
| 上一步，继续 | 先退回第 1 步，再回第 2 步 |
| 停顿两分钟，或在第二个已授权的 AI 询问做到哪了 | 保持第 2 步 |
| 出锅后说做完了，下次生抽少放点 | 完成记录，下次开做提醒口味 |

再在油烟机开启时重复测试打断、追问和没听清的情况。需要点击确认、无法调用工具或擅自跳步的客户端都不能算通过全语音验收。当前不包含主动计时提醒。

## 开发与维护

```sh
python -m venv .venv
# 激活独立环境后运行
python -m pip install -r requirements.txt
python start.py
```

默认端口 8765。Linux 可为 IMAGEIO_FFMPEG_EXE 指定本机 FFmpeg 路径。公网部署显式设置 PUBLIC_URL、OWNER_PASSWORD 和 MASTER_KEY，使用 `postgresql+psycopg://` 格式的 DATABASE_URL。Compose 会自动传入这些参数。模型初值可以由 AI_PROVIDER、AI_BASE_URL、AI_MODEL、AI_AUDIO_MODEL、AI_API_KEY 提供，网页保存的配置优先。

- 当前按个人使用设计，只运行一个服务进程。上传后后台处理，状态在内存中保留约一小时。服务重启后请检查菜谱库再决定是否重传。进度、历史和授权持久化。不同客户端并发修改时使用版本号避免越步。
- 可用工具为 search_recipes、current_step、ask_recipe、cook、collect_recipe。cook 需要最新 version，支持 start、restart、next、back、scale、finish、feedback。对于用量不明确的原料保留原文，推算分开存放。口味备注按菜谱保存。
- 主机端口应仅暴露 HTTPS 代理所需端口。上传前核对素材来源，生产部署建议配置备份、资源限制和访问限流。不要把带私人数据的项目目录发给他人。
- 测试命令如下。embedded-postgres 为可选临时数据库组件，不安装时跳过 PostgreSQL 测试。浏览器测试用独立临时库和临时 Chrome 配置。

```sh
python -m pip install pytest embedded-postgres playwright
python -m pytest -q
python tests/check_web.py
```

参考文档包括 [OpenAI 图像输入](https://developers.openai.com/api/docs/guides/images-vision)、[语音转写](https://developers.openai.com/api/docs/guides/speech-to-text)、[百炼千问 Omni](https://help.aliyun.com/zh/model-studio/qwen-omni)、[豆包插件结构](https://open.doubao.com/document/plugin-docs-center/build/mcp-server-development/plugin-development-spec)、[Kimi 个人插件](https://www.kimi.com/help/plugins-and-skills/create)。
