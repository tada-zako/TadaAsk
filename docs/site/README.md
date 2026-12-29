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

## 发布到 GitHub Pages

[Docs 工作流](../../.github/workflows/docs.yml) 独立构建本站。相关 PR 只校验构建，合并到 `main` 不会自动发布。只有从 `main` 手动运行才上传 `docs/site/.vitepress/dist/` 并部署。发布不需要后端或模型凭据。

1. 通过 PR 将工作流和站点合入 `main`。在仓库 **Settings → Pages → Build and deployment** 中选择 **GitHub Actions**，确认 `github-pages` 环境允许从 `main` 部署。
2. 确认发布版本和授权后，在 **Actions → Docs → Run workflow** 选择 `main`。记录这次运行的提交和部署任务返回的网址。
3. 核对 [英文首页](https://tada-zako.github.io/TadaAsk/) 和 [中文首页](https://tada-zako.github.io/TadaAsk/zh/)，检查「指南」入口、主题截图、引用跳转和带锚点的页面刷新。确认 `share-en.png`、`share-zh.png` 和 `fish.svg` 能从项目子路径访问。

如果构建失败，部署会跳过。若上线后需要回退，通过 PR 恢复上次验收通过的站点及相关资源，合并后再次从 `main` 手动发布并复查。首次发布没有历史版本时，先修复问题再对外分享。
