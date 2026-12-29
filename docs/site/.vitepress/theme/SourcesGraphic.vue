<script setup lang="ts">
import FishIcon from "./FishIcon.vue";
defineProps<{ zh: boolean }>();
</script>
<template>
  <svg
    viewBox="0 0 360 148"
    role="img"
    :aria-label="
      zh
        ? '网页和文件汇入同一个知识库'
        : 'Web pages and files feed one knowledge base'
    "
  >
    <defs>
      <pattern
        id="fish-dots"
        width="9"
        height="9"
        patternUnits="userSpaceOnUse"
      >
        <circle cx="2" cy="2" r="1" fill="var(--line)" />
      </pattern>
      <path
        id="source-line"
        d="M142 38H174Q187 38 187 52V60Q187 74 202 74H235"
        pathLength="100"
      />
      <g id="source-lines">
        <use href="#source-line" />
        <use href="#source-line" transform="translate(0 148) scale(1 -1)" />
      </g>
    </defs>
    <rect width="360" height="148" fill="url(#fish-dots)" />
    <g fill="none">
      <use
        href="#source-lines"
        stroke="var(--mid)"
        stroke-width="1.2"
        stroke-dasharray="2.5 3.5"
      />
      <use class="flow" href="#source-lines" />
    </g>
    <g fill="var(--bg)" stroke="var(--line)">
      <rect x="12" y="16" width="130" height="44" rx="9" />
      <rect x="12" y="88" width="130" height="44" rx="9" />
    </g>
    <g
      stroke="var(--mid)"
      stroke-width="1.4"
      fill="none"
      stroke-linejoin="round"
    >
      <circle cx="36" cy="38" r="9" />
      <ellipse cx="36" cy="38" rx="4" ry="9" />
      <path d="M27 38H45M29 100h9l5 5v14H29zM38 100v5h5M32 110h8m-8 4h6" />
    </g>
    <g
      fill="var(--ink)"
      font-family="Segoe UI,Microsoft YaHei,sans-serif"
      font-size="14"
    >
      <text x="56" y="43">{{ zh ? "帮助中心" : "Help center" }}</text>
      <text x="56" y="115">{{ zh ? "产品手册" : "Manual" }}</text>
    </g>
    <circle r="4" cx="188" cy="74" fill="var(--tint)" />
    <g
      transform="translate(284 76)"
      stroke="var(--ink)"
      stroke-linejoin="round"
      stroke-width="1.6"
    >
      <path fill="var(--bg)" d="M-50 18 0-8 50 18V27L0 53 -50 27Z" />
      <path fill="var(--glow)" d="M-50 7 0-19 50 7V16L0 42 -50 16Z" />
      <path fill="var(--bg)" d="M-50 -5 0-31 50 -5V4L0 30 -50 4Z" />
      <path fill="var(--tint)" d="M-50 -18 0-44 50 -18V-9L0 17 -50 -9Z" />
      <path fill="none" d="M-50 -18 0 8 50 -18M0 8V17" />
      <g
        transform="matrix(.55 .28 -.55 .28 0 -40)"
        stroke="none"
        style="--fish-dot: currentColor; color: var(--ink)"
      >
        <FishIcon />
      </g>
    </g>
  </svg>
</template>

<style scoped>
@media (prefers-reduced-motion: no-preference) {
  .flow {
    stroke: white;
    stroke-width: 1.8;
    stroke-linecap: round;
    stroke-dasharray: 16 120;
    filter: drop-shadow(0 0 1.5px var(--active));
    animation: flow 4s ease-in-out infinite;
  }
  @keyframes flow {
    0% {
      stroke-dashoffset: 17;
    }
    54%,
    100% {
      stroke-dashoffset: -101;
    }
  }
}
</style>
