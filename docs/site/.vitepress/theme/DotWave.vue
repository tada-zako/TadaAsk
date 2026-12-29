<script setup lang="ts">
import { ref, onMounted, onUnmounted } from "vue";

const canvas = ref<HTMLCanvasElement>();
let observer: ResizeObserver;

function paint() {
  const el = canvas.value!;
  const { clientWidth: width, clientHeight: height } = el;
  const ctx = el.getContext("2d");
  if (!width || !height || !ctx) return;
  const scale = Math.min(window.devicePixelRatio, 2);
  el.width = width * scale;
  el.height = height * scale;
  ctx.scale(scale, scale);
  ctx.fillStyle = getComputedStyle(el).getPropertyValue("--tint");
  const gap = width < 440 ? 6 : 7;
  for (let x = 0; x < width; x += gap) {
    const u = x / width;
    const center = 0.6 + 0.29 * Math.sin(5.8 * u - 1.4) - 0.25 * u;
    for (let y = 0; y < height; y += gap) {
      const v = y / height;
      const distance = (v - center) / (0.12 + 0.19 * u);
      // 淡出边缘和截图下方的主题切换区域
      const fade = Math.min(1, (height - y) / 35, y / 35);
      const tabs = Math.exp(
        -Math.pow((u - 0.58) / 0.23, 6) - Math.pow((v - 0.845) / 0.14, 4),
      );
      const strength = Math.exp(-distance * distance) * fade * (1 - tabs);
      if (strength < 0.035) continue;
      ctx.globalAlpha = 0.22 + 0.48 * strength;
      ctx.beginPath();
      ctx.arc(x, y, 0.3 + 2.1 * strength, 0, 2 * Math.PI);
      ctx.fill();
    }
  }
}
onMounted(() => {
  observer = new ResizeObserver(paint);
  observer.observe(canvas.value!);
});
onUnmounted(() => observer.disconnect());
</script>
<template><canvas ref="canvas" aria-hidden="true" /></template>
