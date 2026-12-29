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
    </defs>
    <rect width="360" height="148" fill="url(#fish-dots)" />
    <g
      fill="none"
      stroke="var(--mid)"
      stroke-width="1.2"
      stroke-dasharray="3 4"
    >
      <path
        d="M142 38H174Q187 38 187 52V60Q187 74 202 74H252M141 110H174Q187 110 187 96V87Q187 74 202 74"
      />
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
