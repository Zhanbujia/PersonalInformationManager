import { defineStore } from 'pinia'
import { http, resetSession, setToken, getToken } from '@/api/client'
import type { User } from '@/types'

interface AuthState {
  user: User | null
  loading: boolean
  ready: boolean
}

interface TokenResponse {
  accessToken: string
  user: User
}

export const useAuthStore = defineStore('auth', {
  state: (): AuthState => ({ user: null, loading: false, ready: false }),

  getters: {
    isLoggedIn: (s) => !!s.user,
  },

  actions: {
    async login(email: string, password: string) {
      this.loading = true
      try {
        const res = await http.post<TokenResponse>('/auth/login', { email, password })
        // 换人登录必须先作废旧会话，再进行中的旧请求才不会写进新账号
        resetSession()
        setToken(res.accessToken)
        this.user = res.user
      } finally {
        this.loading = false
      }
    },

    async register(email: string, password: string, displayName?: string) {
      this.loading = true
      try {
        const res = await http.post<TokenResponse>('/auth/register', {
          email,
          password,
          displayName,
        })
        resetSession()
        setToken(res.accessToken)
        this.user = res.user
      } finally {
        this.loading = false
      }
    },

    /** 刷新页面后恢复登录态：有 token 就试着换回用户信息，失败就当未登录。 */
    async bootstrap() {
      if (this.ready) return
      if (!getToken()) {
        this.ready = true
        return
      }
      try {
        this.user = await http.get<User>('/auth/me')
      } catch {
        setToken(null)
        this.user = null
      } finally {
        this.ready = true
      }
    },

    logout() {
      // 先递增代次：在途请求回来后一律判定为过期，不再写入任何 store
      resetSession()
      setToken(null)
      this.user = null
    },
  },
})
