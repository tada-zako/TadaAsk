# TadaAsk 文档站

本站独立使用 VitePress 和 Vue。请安装仓库指定的 Node 24 和 pnpm 11.13.1，在仓库根目录运行以下命令。

```sh
pnpm --dir docs/site install --frozen-lockfile
pnpm --dir docs/site run dev
```

英文站点位于 `/TadaAsk/`，中文站点位于 `/TadaAsk/zh/`。按开发服务器显示的端口访问。预览生产构建时运行以下命令。

```sh
pnpm --dir docs/site run build
pnpm --dir docs/site run preview --host 127.0.0.1 --port 4173
```

打开 [中文首页](http://127.0.0.1:4173/TadaAsk/zh/) 或 [英文首页](http://127.0.0.1:4173/TadaAsk/)。重新构建后请重启静态预览进程，避免它沿用旧的资源清单。

## 编辑内容

- 两种语言的文章分别放在 `src/guide/` 和 `src/zh/guide/`。保持文件名和显式小节锚点一致，切换语言时可以留在同一小节。
- 在 `.vitepress/config.mts` 维护导航、站点子路径和公开网址。发布前核对分享图的绝对地址，站点迁移后重新构建。
- 首页组件和品牌图形位于 `.vitepress/theme/`。截图取自仓库的 `assets/visitor-widget/`，仅导入指定图片。分享图在 `src/public/`，更新首屏设计时同步检查。
- 在 Markdown 围栏中展示嵌入代码。本站不加载问答脚本，不需要后端、模型或运行凭据。

## 当前交付范围

目前包含双语首页、快速开始和 Widget 指南。只有 `.vitepress/dist/` 是可公开的静态文件。完整网址清单、Pages 工作流与发布回退流程将在补全其余指南后接入。
