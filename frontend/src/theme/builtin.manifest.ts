import looseleaf from './looseleaf/manifest'
import illustration from './illustration-studio/manifest'
import watercolor from './watercolor-garden/manifest'
import holographic from './holographic-prism/manifest'
import space from './space-terminal/manifest'
import explorer from './explorer-notebook/manifest'
import type { ThemeManifest } from './contract'

// 仅供直接导入及测试；自动发现只扫描子目录 manifest.ts。
const manifests: readonly ThemeManifest[] = [looseleaf, illustration, watercolor, holographic, space, explorer]
export default manifests
