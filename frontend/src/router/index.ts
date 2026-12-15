import { createRouter, createWebHistory } from 'vue-router'
import { getToken } from '@/api/client'

const routes = [
  { path: '/', redirect: '/today' },
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/Login.vue'),
    meta: { public: true, title: '登录' },
  },
  {
    path: '/today',
    name: 'today',
    component: () => import('@/views/Today.vue'),
    meta: { title: '今日', sub: '今天要推进的事，一眼看清' },
  },
  {
    path: '/capture',
    name: 'capture',
    component: () => import('@/views/Capture.vue'),
    meta: { title: '记一笔', sub: '想到什么先丢进来，整理是后台的事' },
  },
  {
    path: '/inbox',
    // 老深链（/inbox?focus=…）继续可用；新入口走更直观的 /notes
    alias: ['/notes'],
    name: 'inbox',
    component: () => import('@/views/Inbox.vue'),
    meta: { title: '备忘录', sub: '记下的想法、片段与待办 · 文件在资料库' },
  },
  {
    path: '/notebooks',
    name: 'notebooks',
    component: () => import('@/views/Notebooks.vue'),
    meta: { title: '笔记', sub: '按笔记本组织长文，自动保存，后台不改写' },
  },
  {
    path: '/library',
    name: 'library',
    component: () => import('@/views/Library.vue'),
    meta: { title: '资料库', sub: '文件归档、预览与检索' },
  },
  {
    path: '/ask',
    name: 'ask',
    component: () => import('@/views/Ask.vue'),
    meta: { title: '问一句', sub: '基于你自己的记录回答，支持文档与图片' },
  },
  {
    path: '/todos',
    name: 'todos',
    component: () => import('@/views/Todos.vue'),
    meta: { title: '待办', sub: '整理出来要做的事' },
  },
  {
    path: '/digest',
    name: 'digest',
    component: () => import('@/views/Digest.vue'),
    meta: { title: '回顾', sub: '阶段总结与可核对的行动建议' },
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  // 返回上一页时回到离开时的位置；新进入的页面才回到顶部。
  scrollBehavior: (_to, _from, savedPosition) => savedPosition ?? { top: 0 },
})

router.beforeEach((to) => {
  if (to.meta.public) return true
  if (!getToken()) return { name: 'login', query: { redirect: to.fullPath } }
  return true
})

export default router
