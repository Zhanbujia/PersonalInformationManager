/**
 * 新建笔记该落到哪本。
 *
 * 这一条规则现在只有一处：左栏已经没有「未分类」入口，
 * 笔记必须落进一个真实存在的笔记本，否则写进去也没人看得见。
 *
 * 优先级：
 * 1. 调用方显式指定（点某一行上的 ＋）；
 * 2. 当前选中的笔记本；
 * 3. 当前打开的那篇笔记所在的笔记本；
 * 4. 树里的第一本（按传入顺序，调用方给的是树序）。
 *
 * 抽成纯函数是为了能测：这条规则一旦退回「返回 null 表示未分类」，
 * 新建的笔记就会从界面上消失。
 */
export interface NotebookLike {
  id: string
}

export function pickNotebookForNewNote(input: {
  explicit?: string | null
  activeId?: string | null
  openNoteNotebookId?: string | null
  notebooks: NotebookLike[]
}): string | null {
  const { explicit, activeId, openNoteNotebookId, notebooks } = input
  if (explicit) return explicit
  if (activeId) return activeId
  if (openNoteNotebookId) return openNoteNotebookId
  return notebooks[0]?.id ?? null
}
