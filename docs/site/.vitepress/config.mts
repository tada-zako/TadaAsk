import { fileURLToPath } from "node:url";
import { defineConfig, type DefaultTheme } from "vitepress";

const base = "/TadaAsk/";
const siteUrl = new URL(base, "https://tada-zako.github.io");
const screenshots = fileURLToPath(
  new URL("../../../assets/visitor-widget/", import.meta.url),
);

function navigation(zh: boolean): DefaultTheme.Config {
  const prefix = zh ? "/zh/guide/" : "/guide/";
  const start = {
    text: zh ? "快速开始" : "Quick start",
    link: prefix + "quick-start",
  };
  const widget = {
    text: zh ? "Widget 指南" : "Widget guide",
    link: prefix + "widget",
  };
  return {
    nav: [
      {
        text: zh ? "指南" : "Guide",
        link: start.link,
        activeMatch: "^" + prefix,
      },
    ],
    sidebar: {
      [prefix]: [{ text: zh ? "使用指南" : "Guides", items: [start, widget] }],
    },
    outline: { level: 2, label: zh ? "本页内容" : "On this page" },
  };
}

export default defineConfig({
  title: "TadaAsk",
  srcDir: "src",
  base,
  head: [
    ["link", { rel: "icon", href: base + "fish.svg", type: "image/svg+xml" }],
  ],
  transformHead({ pageData, title, description }) {
    if (pageData.isNotFound) return;
    const path = pageData.relativePath
      .replace(/(^|\/)index\.md$/, "$1")
      .replace(/\.md$/, ".html");
    const image = path.startsWith("zh/") ? "share-zh.png" : "share-en.png";
    return [
      ["meta", { property: "og:type", content: "website" }],
      ["meta", { property: "og:title", content: title }],
      ["meta", { property: "og:description", content: description }],
      ["meta", { property: "og:url", content: new URL(path, siteUrl).href }],
      ["meta", { property: "og:image", content: new URL(image, siteUrl).href }],
      ["meta", { name: "twitter:card", content: "summary_large_image" }],
    ];
  },
  themeConfig: {
    siteTitle: false,
    socialLinks: [
      { icon: "github", link: "https://github.com/tada-zako/TadaAsk" },
    ],
  },
  locales: {
    root: { label: "English", lang: "en", themeConfig: navigation(false) },
    zh: {
      label: "简体中文",
      lang: "zh-CN",
      themeConfig: {
        ...navigation(true),
        docFooter: { prev: "上一页", next: "下一页" },
        langMenuLabel: "切换语言",
        sidebarMenuLabel: "菜单",
        returnToTopLabel: "回到顶部",
        darkModeSwitchLabel: "深色模式",
        darkModeSwitchTitle: "切换到深色模式",
        lightModeSwitchTitle: "切换到浅色模式",
        skipToContentLabel: "跳到正文",
      },
    },
  },
  vite: {
    resolve: { alias: { "@screenshots": screenshots } },
    server: { fs: { allow: [".", screenshots] } },
  },
});
