# Animation Patterns Reference

Motion for a deck on the `<deck-stage>` (see `html-template.md`). The deck stage marks the
slide on screen with `data-deck-active`; the renderer sets the same attribute on each slide it
captures, so the PNG, PDF and PPTX show every slide in its finished state. Key every entrance
effect on it, and keep motion short: the slide must read fully without it.

## Effect-to-Feeling Guide

| Feeling | Animations | Visual Cues |
|---------|-----------|-------------|
| **Dramatic / Cinematic** | Slow fade-ins (1-1.5s), large scale transitions (0.9 to 1) | Dark backgrounds, spotlight effects, full-bleed images |
| **Techy / Futuristic** | Neon glow (box-shadow), grid reveals | Grid patterns, monospace accents, cyan/magenta/electric blue |
| **Playful / Friendly** | Bouncy easing (spring physics) | Rounded corners, pastel/bright colors, hand-drawn elements |
| **Professional / Corporate** | Subtle fast animations (200-300ms), clean slides | Navy/slate/charcoal, precise spacing, data visualization focus |
| **Calm / Minimal** | Very slow subtle motion, gentle fades | High whitespace, muted palette, serif typography, generous padding |
| **Editorial / Magazine** | Staggered text reveals, image-text interplay | Strong type hierarchy, pull quotes, grid-breaking layouts, serif headlines + sans body |

## Entrance Animations

```css
:root {
    --ease-out-expo: cubic-bezier(0.16, 1, 0.3, 1);
}

/* Fade + Slide Up (most versatile) */
.reveal {
    opacity: 0;
    transform: translateY(30px);
    transition: opacity 0.6s var(--ease-out-expo),
                transform 0.6s var(--ease-out-expo);
}
section[data-deck-active] .reveal {
    opacity: 1;
    transform: translateY(0);
}

/* Stagger siblings */
section[data-deck-active] .reveal:nth-child(2) { transition-delay: 0.1s; }
section[data-deck-active] .reveal:nth-child(3) { transition-delay: 0.2s; }
section[data-deck-active] .reveal:nth-child(4) { transition-delay: 0.3s; }

/* Scale In */
.reveal-scale {
    opacity: 0;
    transform: scale(0.9);
    transition: opacity 0.6s, transform 0.6s var(--ease-out-expo);
}
section[data-deck-active] .reveal-scale { opacity: 1; transform: scale(1); }

/* Slide from Left */
.reveal-left {
    opacity: 0;
    transform: translateX(-50px);
    transition: opacity 0.6s, transform 0.6s var(--ease-out-expo);
}
section[data-deck-active] .reveal-left { opacity: 1; transform: translateX(0); }

/* Blur In */
.reveal-blur {
    opacity: 0;
    filter: blur(10px);
    transition: opacity 0.8s, filter 0.8s var(--ease-out-expo);
}
section[data-deck-active] .reveal-blur { opacity: 1; filter: blur(0); }
```

## Background Effects

A layered background is `background-color` plus `background-image`, never the `background`
shorthand (kinds/deck.md § Background).

```css
/* Gradient Mesh — layered radial gradients for depth */
.gradient-bg {
    background-color: var(--slide-bg);
    background-image:
        radial-gradient(ellipse at 20% 80%, rgba(120, 0, 255, 0.3) 0%, transparent 50%),
        radial-gradient(ellipse at 80% 20%, rgba(0, 255, 200, 0.2) 0%, transparent 50%);
}

/* Noise Texture — inline SVG for grain */
.noise-bg {
    background-image: url("data:image/svg+xml,..."); /* Inline SVG noise */
}

/* Grid Pattern — subtle structural lines */
.grid-bg {
    background-image:
        linear-gradient(rgba(255,255,255,0.03) 1px, transparent 1px),
        linear-gradient(90deg, rgba(255,255,255,0.03) 1px, transparent 1px);
    background-size: 50px 50px;
}
```

## Troubleshooting

| Problem | Fix |
|---------|-----|
| A family falls back to a system font | Add it to the design system's font link (`&family=<Name+With+Plus>:wght@<weights>`); the renderer reports a face that fails to load |
| Content invisible in the PNG or PDF | The effect is keyed on a class a script adds; key it on `section[data-deck-active]` instead |
| Content invisible with JavaScript off | Nothing to do: the renderer's `out/deck.html` shows every slide's content without JavaScript |
| Performance issues | Prefer `transform`/`opacity` animations; use `will-change` sparingly |
