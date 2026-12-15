import type { ThemeTokens } from './contract'

export type Palette = readonly [string, string, string, string, string, string, string, string, string, string, string, string]
export interface Material {
  radius: string
  body: string
  heading: string
  border: string
  blur: string
  stroke: string
  duration: string
  density: string
  shadow: string
  raised: string
  control: string
  pattern: string
}

export function createTokens(p: Palette, dark: boolean, material: Material, background: string): ThemeTokens {
  return {
    bg: p[0], surface: p[1], 'surface-raised': p[2], 'surface-muted': p[3],
    text: p[4], 'text-muted': p[5], border: p[6], primary: p[7], 'primary-hover': p[8],
    'primary-soft': p[9], 'on-primary': dark ? p[0] : '#ffffff', accent: p[10], 'accent-soft': p[11],
    success: dark ? '#8ce0ae' : '#236844', warning: dark ? '#f5ce7b' : '#80530a',
    danger: dark ? '#ffa5a5' : '#a82d3e', 'focus-ring': p[7],
    shadow: material.shadow, 'shadow-raised': material.raised,
    'radius-sm': `calc(${material.radius} * 0.5)`, 'radius-md': material.radius,
    'radius-lg': `calc(${material.radius} * 1.5)`, 'panel-radius': material.radius,
    'font-body': material.body, 'font-heading': material.heading,
    'page-background': background, 'decoration-opacity': dark ? '0.18' : '0.28',
    'sidebar-bg': p[3], 'sidebar-text': p[4], 'sidebar-muted': p[5],
    'sidebar-hover': p[9], 'sidebar-selected': p[9], 'border-style': material.border,
    'control-shadow': material.control, 'material-blur': material.blur,
    'icon-stroke': material.stroke, 'motion-duration': material.duration,
    'decoration-pattern': material.pattern, 'layout-density': material.density,
    'panel-accent': p[10], 'panel-image': material.pattern,
  }
}
