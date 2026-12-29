<script setup lang="ts">
import { computed, ref } from "vue";
import { useData, withBase } from "vitepress";
import defaultImage from "@screenshots/index-01-widget.png";
import customImage from "@screenshots/index-02-widget-custom-theme.png";
import SourcesGraphic from "./SourcesGraphic.vue";
import DotWave from "./DotWave.vue";

const { lang } = useData();
const zh = computed(() => lang.value === "zh-CN");
const guide = computed(() => withBase(zh.value ? "/zh/guide/" : "/guide/"));
const start = computed(() => guide.value + "quick-start.html");
const widget = computed(() => guide.value + "widget.html");
const position = computed(() => widget.value + "#button-position");
const repo = "https://github.com/tada-zako/TadaAsk";
const custom = ref(false);
</script>

<template>
  <main class="landing">
    <section class="hero">
      <DotWave class="wave" />
      <div>
        <div class="tag">
          {{ zh ? "开源 · 自托管问答组件" : "Open source · Self-hosted Q&A" }}
        </div>
        <h1 v-if="zh">把知识库<br />嵌进<span class="key">网站</span></h1>
        <h1 v-else class="english">
          Your knowledge base, <span class="key">embedded</span>
        </h1>
        <p>
          {{
            zh
              ? "用网页和文件搭建自己的知识库。访客在你的网站上提问，点开引用就能核对原文。"
              : "Host your own knowledge base. Visitors can ask questions right on your site and follow citations back to your pages and files."
          }}
        </p>
        <div class="links">
          <a class="cta" :href="start"
            >{{ zh ? "快速开始" : "Get started" }}
            <span aria-hidden="true">→</span></a
          >
          <a class="gh" :href="repo"
            ><svg
              width="17"
              height="17"
              viewBox="0 0 24 24"
              fill="currentColor"
              aria-hidden="true"
            >
              <path
                d="M12 .65a11.7 11.7 0 0 0-3.7 22.8c.6.1.8-.25.8-.57v-2.2c-3.35.72-4.05-1.42-4.05-1.42-.54-1.38-1.34-1.75-1.34-1.75-1.08-.74.08-.73.08-.73 1.2.08 1.83 1.23 1.83 1.23 1.07 1.82 2.8 1.29 3.48.98.11-.77.42-1.29.76-1.59-2.68-.31-5.49-1.34-5.49-5.98 0-1.32.47-2.4 1.23-3.24-.12-.3-.53-1.52.12-3.2 0 0 1.01-.33 3.33 1.24a11.7 11.7 0 0 1 6.06 0c2.32-1.57 3.33-1.24 3.33-1.24.65 1.68.24 2.9.12 3.2.76.84 1.23 1.92 1.23 3.24 0 4.65-2.82 5.67-5.5 5.97.43.38.82 1.1.82 2.24v3.35c0 .32.22.68.83.57A11.7 11.7 0 0 0 12 .65Z"
              />
            </svg>
            GitHub</a
          >
        </div>
      </div>
      <figure class="picture">
        <div class="shot">
          <div class="shot-window" :class="{ custom }">
            <img
              v-if="!custom"
              :src="defaultImage"
              :alt="
                zh
                  ? '默认深色问答面板嵌在 Arcfield Docs 文档站右下角'
                  : 'Default dark widget on the Arcfield Docs site'
              "
              fetchpriority="high"
            />
            <img
              v-else
              :src="customImage"
              :alt="
                zh
                  ? 'Northwind Notes 上自定义的浅色问答面板与引用'
                  : 'Custom light widget showing citations on Northwind Notes'
              "
            />
          </div>
        </div>
        <figcaption>
          <div
            class="picker"
            role="group"
            :aria-label="zh ? '切换嵌入效果截图' : 'Widget screenshots'"
          >
            <button :aria-pressed="!custom" @click="custom = false">
              {{ zh ? "默认主题" : "Default theme" }}
            </button>
            <button :aria-pressed="custom" @click="custom = true">
              {{ zh ? "自定义主题" : "Custom theme" }}
            </button>
          </div>
        </figcaption>
      </figure>
    </section>
    <div class="how">
      <section>
        <h2>{{ zh ? "自己配置知识库" : "Choose your sources" }}</h2>
        <p>
          {{
            zh
              ? "导入网页和文件，按项目选择访客可用的资料。内容更新后，在控制台同步并重建索引。"
              : "Add web pages and files. Choose which sources each project shares with visitors, then refresh the index when your content changes."
          }}
        </p>
        <div class="art"><SourcesGraphic :zh="zh" /></div>
        <a class="more" :href="start + '#sources'"
          >{{ zh ? "如何准备资料" : "Prepare your sources" }} →</a
        >
      </section>
      <section>
        <h2>{{ zh ? "在原站加上问答入口" : "Embed on your site" }}</h2>
        <p>
          {{
            zh
              ? "把控制台生成的代码贴进现有页面。按钮放在哪、助手叫什么、用什么配色，都由你决定。"
              : "Paste the snippet from your console into an existing page. Set the button position, assistant name and colors to match your site."
          }}
        </p>
        <div class="art">
          <div class="codebox">
            <small
              >&lt;/&gt;　HTML ·
              {{ zh ? "属性节选" : "Selected attributes" }}</small
            >
            <pre>&lt;tada-ask-widget
  assistant-title=<em>"{{zh?'文档助手':'Docs Assistant'}}"</em>
  launcher-position=<em>"bottom-left"</em>
&gt;&lt;/tada-ask-widget&gt;</pre>
          </div>
        </div>
        <a class="more" :href="widget"
          >{{ zh ? "如何接入组件" : "Embed the widget" }} →</a
        >
      </section>
    </div>
    <section class="example">
      <div>
        <div class="overline">
          {{ zh ? "带引用的问答示例" : "Example answer with a citation" }}
        </div>
        <h2>
          {{
            zh
              ? "怎样把问答按钮放在左下角？"
              : "How do I move the button to the bottom left?"
          }}
        </h2>
        <p v-if="zh">
          在组件标签里设置 <code>launcher-position="bottom-left"</code>。
        </p>
        <p v-else>
          Set <code>launcher-position="bottom-left"</code> on the widget.
        </p>
        <a class="cite" :href="position"
          ><span class="number">1</span
          >{{
            zh ? "Widget 指南 · 按钮位置" : "Widget guide · Button position"
          }}
          →</a
        >
      </div>
      <div class="paper-stack">
        <article class="paper">
          <div class="flag"></div>
          <div class="pagehead">
            <svg
              width="15"
              height="16"
              viewBox="0 0 16 17"
              stroke="currentColor"
              fill="none"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path d="M3 1h7l4 4v11H3zM10 1v4h4M6 8h5M6 11h4" /></svg
            >{{
              zh ? "Widget 指南　/　按钮位置" : "Widget guide / Button position"
            }}
          </div>
          <p v-if="zh">
            问答按钮默认在右下角。<mark
              >要移到左下角，请将 <code>launcher-position</code> 设为
              <code>bottom-left</code>。</mark
            >
          </p>
          <p v-else>
            The button starts in the bottom right.
            <mark
              >To move it to the bottom left, set
              <code>launcher-position</code> to <code>bottom-left</code>.</mark
            >
          </p>
        </article>
      </div>
    </section>
    <section class="end">
      <div>
        <h2>
          {{
            zh ? "在自己的服务器上部署 TadaAsk" : "Run TadaAsk on your server"
          }}
        </h2>
        <p>
          {{
            zh
              ? "用 Docker Compose 启动服务，创建第一个项目。"
              : "Start the services with Docker Compose and create your first project."
          }}
        </p>
      </div>
      <a class="cta" :href="start"
        >{{ zh ? "查看部署步骤" : "Deployment steps" }} →</a
      >
    </section>
    <footer class="foot">
      <span>TadaAsk · MIT License</span>
      <a :href="repo">GitHub ↗</a>
      <a :href="repo + '/releases'">{{ zh ? "版本记录" : "Releases" }} ↗</a>
    </footer>
  </main>
</template>

<style scoped src="./home.css"></style>
