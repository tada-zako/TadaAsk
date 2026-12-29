# TadaAsk 文档站

本站独立使用 VitePress 和 Vue。请在仓库根目录运行以下命令。

```sh
pnpm --dir docs/site install --frozen-lockfile
pnpm --dir docs/site run dev
```

英文站点位于 `/TadaAsk/`，中文站点位于 `/TadaAsk/zh/`。按开发服务器显示的端口访问。预览生产构建时运行以下命令。

```sh
pnpm --dir docs/site run build
pnpm --dir docs/site run preview --host 127.0.0.1 --port 4173
```

打开 [中文首页](http://127.0.0.1:4173/TadaAsk/zh/) 或 [英文首页](http://127.0.0.1:4173/TadaAsk/)。

## 编辑内容

- 两种语言的文章分别放在 `src/guide/` 和 `src/zh/guide/`。保持文件名和显式小节锚点一致，切换语言时可以留在同一小节。
- 在 `.vitepress/config.mts` 维护导航、站点子路径和公开网址。发布前核对分享图的绝对地址，站点迁移后重新构建。
- 首页组件和品牌图形位于 `.vitepress/theme/`。

## 发布到 GitHub Pages

[Docs 工作流](../../.github/workflows/docs.yml) 独立构建本站。
