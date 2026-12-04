import { defineStore } from 'pinia'
import { ApiError, getToken, http } from '@/api/client'
import { getApiBase } from '@/api/endpoint'

const captureOwner = () => ({ token: getToken(), base: getApiBase() })
const ownerCurrent = (snapshot: ReturnType<typeof captureOwner>) =>
  snapshot.token === getToken() && snapshot.base === getApiBase()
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
      const owner = captureOwner()
      const r = await http.get<{ sessions: ChatSession[] }>('/sessions')
      if (ownerCurrent(owner)) this.sessions = r.sessions
    },

    newSession() {
      this.stop()
      this.controller = null
      this.streaming = false
      this.uploading = false
      this.messages = []
      this.sessionId = null
      this.error = null
      this.pending = []
    },

    async openSession(id: string) {
      this.newSession()
      const owner = captureOwner()
      // 会话加载也使用唯一控制器，阻止较慢的旧请求覆盖新选择。
      const controller = new AbortController()
      this.controller = controller
      const r = await http.get<{ messages: ChatMessage[] }>(`/sessions/${id}/messages`)
      if (!ownerCurrent(owner) || this.controller !== controller) return
      this.controller = null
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
      const owner = captureOwner()
      const messages = this.messages
      this.uploading = true
      try {
        const form = new FormData()
        form.append('file', file)
        const a = await http.upload<ChatAttachment>('/ask/attachments', form)
        if (ownerCurrent(owner) && this.messages === messages) this.pending.push(a)
        return a
      } finally {
        if (ownerCurrent(owner) && this.messages === messages) this.uploading = false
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
        scope: [...collectionIds],
      })
      const answer: ChatMessage = {
        id: uid(),
        role: 'assistant',
        content: '',
        citations: [],
        artifacts: [],
        streaming: true,
        status: 'streaming',
        request: { query: text, attachments: atts, collectionIds: [...collectionIds] },
        stage: 'retrieving',
        scope: collectionIds.length ? collectionIds : null,
      }
      this.messages.push(answer)
      // 关键：push 进 reactive 数组后，必须改用数组里的「代理对象」继续赋值。
      // 直接改局部原始对象 answer 不经过 Vue 的 proxy，**不会触发任何视图更新**，
      // 表现就是：token 一直在悄悄累加，直到结束时 streaming 翻转才一次性显示。
      const live = this.messages[this.messages.length - 1]

      this.streaming = true
      const controller = new AbortController()
      this.controller = controller
      const owner = captureOwner()
      const current = () => ownerCurrent(owner) && this.controller === controller
      let completed = false

      try {
        for await (const ev of streamAsk(
          {
            query: text,
            sessionId: this.sessionId,
            clientTurnId: uid(),
            attachmentIds: atts.map((a) => a.id),
            collectionIds: collectionIds.length ? collectionIds : undefined,
          },
          controller.signal,
        )) {
          if (!current()) break
          if (controller.signal.aborted) break
          if (ev.event === 'meta') {
            const sid = ev.data.sessionId as string | undefined
            if (sid && sid !== this.sessionId) {
              this.sessionId = sid
              this.loadSessions().catch(() => void 0)
            }
            // 服务端已受理，附件从待发送区移除
            if (atts.length) this.pending = this.pending.filter((a) => !atts.some((sent) => sent.id === a.id))
          } else if (ev.event === 'status') {
            live.stage = ev.data.stage
            if (ev.data.stage === 'writing') live.mayHaveSideEffects = true
          } else if (ev.event === 'token') {
            live.stage = 'answering'
            live.content += ev.data.t ?? ''
          } else if (ev.event === 'citation') {
            live.citations.push(ev.data as Citation)
          } else if (ev.event === 'artifact') {
            // 工具生成并入库的文件：立刻显示卡片，不必等回答结束
            live.mayHaveSideEffects = true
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
            completed = true
            live.status = 'completed'
            break
          } else if (ev.event === 'error') {
            if (Array.isArray(ev.data.artifacts)) live.artifacts = ev.data.artifacts
            live.mayHaveSideEffects ||= ev.data.mayHaveSideEffects === true
            live.status = 'failed'
            throw new Error(ev.data.message ?? '回答失败，请稍后重试')
          }
        }
        if (current() && !completed && !controller.signal.aborted) {
          throw new Error('连接已中断：未收到完成确认，回答可能不完整')
        }
        if (current() && completed) this.loadSessions().catch(() => void 0)
      } catch (err) {
        if (!current()) return
        if (controller.signal.aborted) {
          live.status = 'stopped'
        } else {
          live.status = live.status === 'failed' || err instanceof ApiError ? 'failed' : 'interrupted'
          live.error = (err as Error).message
          this.error = live.error
        }
      } finally {
        if (current()) {
          if (!completed && controller.signal.aborted) live.status = 'stopped'
          live.streaming = false
          live.stage = undefined
          this.streaming = false
          this.controller = null
        }
      }
    },

    stop() {
      this.controller?.abort()
      for (const message of this.messages) {
        if (!message.streaming) continue
        message.status = 'stopped'
        message.streaming = false
        message.stage = undefined
      }
    },

    restoreQuestion(id: string) {
      if (this.streaming) return null
      const request = this.messages.find((m) => m.id === id)?.request
      if (!request) return null
      this.pending = [...request.attachments]
      return { query: request.query, collectionIds: [...request.collectionIds] }
    },

    /** 会话切换（退出 / 换账号 / 切服务器）时清空对话与历史列表。 */
    reset() {
      this.newSession()
      this.sessions = []
      this.error = null
    },
  },
})
