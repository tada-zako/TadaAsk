<script setup lang="ts">
import FishIcon from "./FishIcon.vue";
</script>
<template>
  <svg
    width="134"
    height="36"
    viewBox="0 0 134 36"
    role="img"
    aria-label="TadaAsk"
  >
    <g transform="scale(.44)"><FishIcon /></g>
    <g transform="translate(40 9) scale(.385)">
      <g fill="currentColor" fill-rule="evenodd">
        <path d="M0 3H36V12H23V46H13V12H0Z" />
        <path
          id="tada-letter"
          d="M31 30C31 20 37 13 46 13Q52 13 55 18V14H64V46H55V42Q52 47 46 47C37 47 31 40 31 30ZM40.5 30C40.5 35.1 43.4 38.8 48 38.8S55.6 35.2 55.6 30 52.6 21.2 48 21.2 40.5 24.9 40.5 30Z"
        />
        <use href="#tada-letter" x="36" />
        <path d="M91 0H100V20H91Z" />
        <use href="#tada-letter" x="72" />
        <path
          d="M138 46L153 3H165L181 46H170L167 37H151L148 46ZM154 28.8H164L159 13Z"
        />
        <path
          d="M180 36.5L189 35Q190 40.2 195.7 40.2Q200 40.2 200 37.4C200 32.9 181.4 36.6 181.4 23.8Q181.4 13 195 13 207 13 208.6 22.5L200 24Q199 19.7 194.6 19.7Q190.4 19.7 190.4 22.6C190.4 27.2 209 23.6 209 36Q209 47 195.2 47Q182.3 47 180 36.5Z"
        />
        <path
          d="M212 0H221V26L232 14H243L230.4 28.1L244 46H232.5L223.8 34.2L221 37V46H212Z"
        />
      </g>
    </g>
  </svg>
</template>
