<script setup>
// Stable silhouettes even when the form re-renders.
function shore(start, end, base, height, count) {
  let path = ''
  for (let i = 0; i <= count; i++) {
    const t = i / count
    const x = Math.round(start + t * (end - start))
    const rise = height * Math.pow(1 - t, 1.45)
    const y = Math.round(base - rise * (.84 + .11 * Math.cos(i * .21)))
    const h = Math.round((rise + 8) * (.16 + .42 * Math.sin(i * 43) ** 2))
    const w = Math.ceil(h * .22)
    path += `M${x} ${y-h}l${w} ${h}h${-2*w}Z`
    path += `M${x-w} ${y-2}h${2*w}V${base}H${x-w}Z`
  }
  return path
}
const left = shore(0, 338, 587, 108, 136)
const right = shore(1440, 575, 564, 184, 320)
const stars = Array.from({length: 85}, (_, i) =>
  `M${i * 137 % 1440} ${i * i * 53 % 297}h.1`
).join('')
const ripples = Array.from({length: 72}, (_, i) => {
  const x = 448 + Math.cos(i * 17) * (30 + i * 1.6)
  return `M${x} ${563 + i * 3.6}h${4 + (i * 31 % 43)}`
}).join('')
</script>

<template>
  <svg class="cg-landscape" viewBox="0 0 1440 900" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <defs>
      <linearGradient id="sky" x2="0" y2="1">
        <stop stop-color="var(--zenith)" />
        <stop offset=".65" stop-color="var(--air)" />
        <stop offset="1" stop-color="var(--horizon)" />
      </linearGradient>
      <linearGradient id="lake" x2="0" y2="1">
        <stop stop-color="var(--horizon)" />
        <stop offset=".33" stop-color="var(--air)" />
        <stop offset="1" stop-color="var(--water)" />
      </linearGradient>
      <radialGradient id="halo">
        <stop stop-color="var(--light)" />
        <stop offset="1" stop-color="var(--light)" stop-opacity="0" />
      </radialGradient>
      <g id="ridge">
        <path fill="var(--far)" d="M0 365L139 445 228 375 248 384 294 344 338 390 366 382 422 424 473 446 539 418 567 422 705 321 726 334 758 294 849 362 872 356 975 411 1320 310 1440 341V560H0Z"/>
        <path fill="#fff" opacity=".55" d="M173 418L228 375 248 384 294 344 338 390 366 382 422 424 365 396 348 409 325 400 294 362 300 392 274 385 235 415 241 394 224 388ZM611 390L705 321 726 334 758 294 849 362 872 356 959 403 873 372 858 386 805 352 814 371 760 316 722 380 732 348 705 335Z"/>
        <path fill="var(--mid)" d="M0 264L104 357 126 354 158 384 256 432 294 438 381 484 463 493 550 476 661 424 685 428 748 401 836 406 951 375 1189 420 1440 244V560H0Z"/>
        <path fill="var(--near)" d="M0 372Q136 404 212 460T455 531Q543 513 658 489T879 403L1440 392V560H0Z"/>
        <path fill="var(--air)" opacity=".42" d="M0 469Q355 565 719 504T1440 450V560H0Z"/>
      </g>
      <path id="pine" d="M0 0L-9 36 -4 33 -15 60 -8 56 -21 86 -12 82 -28 117 -4 110 -3 140H3L4 110 26 117 12 84 20 88 8 56 15 61 4 32 9 36Z"/>
    </defs>
    <path fill="url(#sky)" d="M0 0H1440V565H0Z"/>
    <path class="cg-stars" :d="stars" stroke="white" stroke-width="2" stroke-linecap="round"/>
    <ellipse cx="465" cy="420" rx="525" ry="364" fill="url(#halo)"/>
    <circle cx="465" cy="382" r="58" fill="#fffdf0"/>
    <g fill="#fff" class="cg-clouds">
      <path d="M-110 245Q54 230 114 237Q173 192 238 235Q269 233 299 246L520 254H-110ZM450 153Q519 143 592 145Q647 112 700 142Q720 132 767 148L1010 161ZM864 299Q1230 282 1280 268Q1340 221 1420 266L1550 298Z"/>
      <path opacity=".68" d="M65 274L348 266 405 274ZM318 368L463 358 531 363ZM741 181L963 174 1102 181Z"/>
    </g>
    <use href="#ridge"/>
    <path fill="url(#lake)" d="M0 560H1440V900H0Z"/>
    <use href="#ridge" transform="translate(0 1120) scale(1 -1)" opacity=".24"/>
    <ellipse cx="465" cy="568" rx="140" ry="322" fill="url(#halo)" opacity=".76"/>
    <path :d="ripples" stroke="#fffef3" stroke-width="2" stroke-linecap="round" opacity=".85"/>
    <path :d="right" fill="var(--near)"/>
    <path :d="left" fill="var(--forest)"/>
    <path stroke="var(--forest)" opacity=".5" stroke-width="3" d="M0 594H255M126 601H295M633 570H974M766 581H1113M0 617H180"/>
    <g transform="translate(552 622)">
      <path fill="#fffcf0" d="M0 0V-47L-23 0ZM4 0V-34L22 0Z"/>
      <path fill="var(--forest)" d="M-29 3H28L21 10H-22Z"/>
      <path stroke="var(--forest)" stroke-linecap="round" opacity=".52" stroke-width="2" d="M-33 13H35M-21 18H18M-4 23H7"/>
    </g>
    <g fill="var(--ink)">
      <path d="M0 646Q112 662 187 753L262 783 290 815 404 839 517 900H0ZM1440 632L1247 724 1192 781 1055 791 967 853 721 900H1440Z"/>
      <use href="#pine" transform="translate(27 393) scale(2.6)"/>
      <use href="#pine" transform="translate(112 522) scale(1.8)"/>
      <use href="#pine" transform="translate(168 624) scale(1.3)"/>
      <use href="#pine" transform="translate(212 701) scale(.8)"/>
      <use href="#pine" transform="translate(1390 417) scale(2.4)"/>
      <use href="#pine" transform="translate(1302 561) scale(1.7)"/>
      <use href="#pine" transform="translate(1233 655)"/>
    </g>
    <path d="M-30 159C132 68 375 87 360 185C350 250 230 189 320 153S499 271 569 222" fill="none" stroke="white" stroke-width="2.5" stroke-linecap="round" stroke-dasharray="6 10" opacity=".8"/>
    <g class="cg-plane">
      <path fill="#fff" d="M554 196L658 165 603 242 592 213Z"/>
      <path fill="#7197dc" d="M580 208L658 165 592 213 577 233Z"/>
      <path fill="#d8ebff" d="M658 165L592 213 603 242Z"/>
      <path fill="#466cb8" d="M577 233L592 213 596 223Z"/>
    </g>
  </svg>
</template>

<style>
.cg-landscape {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  --zenith: #719ff2;
  --air: #cde8ff;
  --horizon: #ffcdad;
  --light: #ffe5af;
  --water: #6594e9;
  --far: #b0bee7;
  --mid: #879edb;
  --near: #5b80c2;
  --forest: #395f9c;
  --ink: #233f77;
}
[data-theme="dark"] .cg-landscape {
  --zenith: #0c173c;
  --air: #3d5296;
  --horizon: #b689ba;
  --light: #abbcff;
  --water: #182e64;
  --far: #5366a7;
  --mid: #304481;
  --near: #1c3265;
  --forest: #112553;
  --ink: #091636;
}
.cg-stars { opacity: 0; }
[data-theme="dark"] .cg-stars { opacity: .66; }
.cg-clouds { opacity: .44; }
[data-theme="dark"] .cg-clouds { opacity: .12; }
@media (prefers-reduced-motion: no-preference) {
  .cg-clouds { animation: cg-drift 40s ease-in-out infinite alternate; }
  .cg-plane { animation: cg-glide 6s ease-in-out infinite; }
}
@keyframes cg-drift { to { transform: translateX(80px); } }
@keyframes cg-glide { 50% { transform: translate(12px, -11px); } }
</style>
