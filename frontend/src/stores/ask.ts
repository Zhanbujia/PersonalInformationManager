import { defineStore } from 'pinia'
import { http } from '@/api/client'
import { streamAsk } from '@/api/sse'
import type { ChatArtifact, ChatAttachment, ChatMessage, ChatSession, Citation } from '@/types'

let seq = 0
const uid = () => `${Date.now()}-${seq++}`

interface AskState {
  sessions: ChatSession[]
  messages: ChatMessage[]
  sessionId: string | null
  streaming: boolean
  error: string | null
  controller: AbortController | null
  /** 待随下一条消息发送的附件 */
  pending: ChatAttachment[]
  uploading: boolean
}

export const useAskStore = defineStore('ask', {
  state: (): AskState => ({
    sessions: [],
    messages: [],
    sessionId: null,
    streaming: false,
    error: null,
    controller: null,
    pending: [],
    uploading: false,
  }),

  getters: {
    /** 顶栏显示的会话标题；新对话（未落库）时为空 */
    currentTitle: (state) =>
      state.sessions.find((s) => s.id === state.sessionId)?.title || '',
  },

  actions: {
    async loadSessions() {
      const r = await http.get<{ sessions: ChatSession[] }>('/sessions')
      this.sessions = r.sessions
    },

    newSession() {
      if (this.streaming) this.stop()
      this.messages = []
      this.sessionId = null
      this.error = null
      this.pending = []
    },

    async openSession(id: string) {
      if (this.streaming) this.stop()
      this.error = null
      this.pending = []
      const r = await http.get<{ messages: ChatMessage[] }>(`/sessions/${id}/messages`)
      this.sessionId = id
      this.messages = r.messages.map((m) => ({
        ...m,
        citations: m.citations ?? [],
        attachments: m.attachments ?? [],
        artifacts: m.artifacts ?? [],
      }))
    },

    async deleteSession(id: string) {
      await http.del(`/sessions/${id}`)
      if (this.sessionId === id) this.newSession()
      await this.loadSessions()
    },

    async renameSession(id: string, title: string) {
      await http.patch(`/sessions/${id}`, { title })
      await this.loadSessions()
    },

    async uploadAttachment(file: File): Promise<ChatAttachment> {
      this.uploading = true
      try {
        const form = new FormData()
        form.append('file', file)
        const a = await http.upload<ChatAttachment>('/ask/attachments', form)
        this.pending.push(a)
        return a
      } finally {
        this.uploading = false
      }
    },

    removePending(id: string) {
      this.pending = this.pending.filter((a) => a.id !== id)
    },

    async send(query: string, collectionIds: string[] = []) {
      const text = query.trim()
      if (this.streaming) return
      if (!text && !this.pending.length) return

      this.error = null
      const atts = [...this.pending]
      this.messages.push({
        id: uid(),
        role: 'user',
        content: text,
        citations: [],
        attachments: atts,
      })
      const answer: ChatMessage = {
        id: uid(),
        role: 'assistant',
        content: '',
        citations: [],
        artifacts: [],
        streaming: true,
        stage: 'retrieving',
        scope: collectionIds.length ? collectionIds : null,
      }
      this.messages.push(answer)
      // 关键：push 进 reactive 数组后，必须改用数组里的「代理对象」继续赋值。
      // 直接改局部原始对象 answer 不经过 Vue 的 proxy，**不会触发任何视图更新**，
      // 表现就是：token 一直在悄悄累加，直到结束时 streaming 翻转才一次性显示。
      const live = this.messages[this.messages.length - 1]

      this.streaming = true
      this.controller = new AbortController()

      try {
        for await (const ev of streamAsk(
          {
            query: text,
            sessionId: this.sessionId,
            clientTurnId: uid(),
            attachmentIds: atts.map((a) => a.id),
            collectionIds: collectionIds.length ? collectionIds : undefined,
          },
          this.controller.signal,
        )) {
          if (ev.event === 'meta') {
            const sid = ev.data.sessionId as string | undefined
            if (sid && sid !== this.sessionId) {
              this.sessionId = sid
              this.loadSessions().catch(() => void 0)
            }
            // 服务端已受理，附件从待发送区移除
            if (atts.length) this.pending = []
          } else if (ev.event === 'status') {
            live.stage = ev.data.stage
          } else if (ev.event === 'token') {
            live.stage = 'answering'
            live.content += ev.data.t ?? ''
          } else if (ev.event === 'citation') {
            live.citations.push(ev.data as Citation)
          } else if (ev.event === 'artifact') {
            // 工具生成并入库的文件：立刻显示卡片，不必等回答结束
            live.artifacts = [...(live.artifacts ?? []), ev.data as ChatArtifact]
            live.stage = 'answering'
          } else if (ev.event === 'done') {
            if (Array.isArray(ev.data.citations)) {
              // done 里是权威名单，覆盖中间累积的（防止重复）
              live.citations = ev.data.citations as Citation[]
            }
            if (Array.isArray(ev.data.artifacts)) {
              live.artifacts = ev.data.artifacts as ChatArtifact[]
            }
            live.tokens = ev.data.tokens
          } else if (ev.event === 'error') {
            this.error = ev.data.message ?? '回答失败，请重试'
          }
        }
        this.loadSessions().catch(() => void 0)
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          this.error = (err as Error).message
        }
      } finally {
        live.streaming = false
        live.stage = undefined
        this.streaming = false
        this.controller = null
      }
    },

    stop() {
      this.controller?.abort()
    },

    reset() {
      this.newSession()
    },
  },
})
