import { defineStore } from 'pinia'
import { http } from '@/api/client'
import type { Overview } from '@/types'

/**
 * 首页与侧栏徽记共用的聚合数据。
 * 纯读接口，不触发模型，所以可以在导航时放心刷新。
 */
export const useOverviewStore = defineStore('overview', {
  state: () => ({
    data: null as Overview | null,
    loading: false,
    error: '' as string,
  }),

  actions: {
    async fetch() {
      this.loading = true
      this.error = ''
      try {
        this.data = await http.get<Overview>('/overview')
      } catch (err) {
        this.error = (err as Error).message
      } finally {
        this.loading = false
      }
    },
  },
})
