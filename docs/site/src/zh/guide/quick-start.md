---
description: 用 Docker Compose 在本地启动 TadaAsk，设置管理员凭据、知识来源和访客模型。
---

# 快速开始

本指南用 Docker Compose 在本机启动控制台和后端。你将创建一个项目，选好访客可用的资料，再把问答组件嵌入网站。

## 准备配置 {#setup}

准备 Git、Docker 和 Compose 插件。首次安装时运行以下命令。已有项目请进入仓库根目录，保留现有的环境文件。

```sh
git clone https://github.com/tada-zako/TadaAsk.git
cd TadaAsk
cp backend/.env.example backend/.env
cp .env.docker.example .env
```

根目录的 `.env` 控制端口和外部地址，本地体验可以保留默认值。打开 `backend/.env`，修改以下配置。

- `ADMIN_USERNAME` 和 `ADMIN_PASSWORD` 用于登录控制台，换成自己的账号和强密码。
- `JWT_SECRET_KEY` 用于签发登录令牌。
- `PROVIDER_API_KEY_ENCRYPTION_KEY` 用于加密模型服务密钥，需要 Fernet 格式。
- 首次安装把 `PROVIDER_API_KEY_PREVIOUS_ENCRYPTION_KEYS` 设为 `""`。模板里的旧密钥占位符会导致初始化失败。

用 Python 3 在本机分别生成登录密钥和加密密钥，按顺序填入对应字段。妥善保存这两个值，不要提交环境文件。

```sh
python -c "import secrets; print(secrets.token_hex(32))"
python -c "import base64, secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
```

## 启动服务 {#start}

在仓库根目录执行以下命令。

```sh
docker compose up -d --build
docker compose ps
```

首次启动可能需要下载嵌入和重排模型。等待两个服务就绪，打开 本地控制台 `http://localhost:8080`，用刚才配置的管理员账号登录。如果等待时间过长，运行 `docker compose logs -f backend` 查看下载和启动进度。

默认端口只绑定到宿主机的 `127.0.0.1`。SQLite、向量索引、上传文件和模型缓存保存在挂载到后端 `/app/data` 的 `tadaask-data` 卷中。停止服务可用 `docker compose down`，添加 `-v` 会删除数据卷。

## 配置知识库 {#sources}

1. 在控制台创建项目，再进入 **数据源 → 创建数据源**。先用一份适合公开的资料验证流程。
2. 选择本地文件并上传，或选择网页抓取，逐条填写完整页面 URL 并执行 **同步抓取**。
3. 在条目列表勾选文件或页面，执行 **索引** 并等待处理完成。网页同步只负责抓取，完成索引后才能检索。
4. 确认资料适合公开，再开启 **对访客 RAG 公开**。在项目的 **已关联数据源** 中选择 **导入数据源**，绑定刚才创建的来源。

访客只能检索已关联、已公开且索引完成的内容。管理员能搜到私有资料，访客无法使用这些资料。

## 启用访客问答 {#visitor}

在 **API Keys** 中配置模型提供商并启用模型。进入 **项目设置 → 访客助手**，选择默认模型，开启 **使用知识库** 并保存。使用外部模型前请确认费用和资料处理方式。

在自己的网站上接入前，确保访客浏览器能访问 TadaAsk 服务。公开部署请配置 HTTPS 反向代理，把根目录 `.env` 中的 `TADAASK_PUBLIC_URL` 改成服务地址，例如 `https://ask.example.com`，重新执行 `docker compose up -d --build`。随后按 [Widget 指南](./widget.md) 登记站点并复制代码。
