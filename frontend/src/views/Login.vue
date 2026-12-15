<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import ThemeSwitcher from '@/components/ThemeSwitcher.vue'
import ThemeArtwork from '@/components/ThemeArtwork.vue'
import { useAuthStore } from '@/stores/auth'
import { ApiError } from '@/api/client'
import {
  DEFAULT_REMOTE_HOST,
  getApiBase,
  hasCustomApiBase,
  isNativeApp,
  normalizeApiBase,
  setApiBase,
} from '@/api/endpoint'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()

const mode = ref<'login' | 'register'>('login')
const email = ref('')
const password = ref('')
const displayName = ref('')
const error = ref('')

/**
 * 服务器地址只在原生壳里出现。
 * Web 版前后端同域，填这个只会让人困惑；原生壳没有它根本连不上任何东西。
 */
const native = isNativeApp()
// 存过自定义地址的以用户存的为准；没有则用构建时预置的默认地址（可能为空）
const serverInput = ref(
  hasCustomApiBase()
    ? getApiBase().replace(/\/api$/i, '')
    : isNativeApp()
      ? DEFAULT_REMOTE_HOST
      : '',
)
/** 构建时是否预置了默认服务器。没有预置时首次打开直接展开输入框让用户填。 */
const hasDefaultHost = !!DEFAULT_REMOTE_HOST
const testing = ref(false)
const testResult = ref<{ ok: boolean; msg: string } | null>(null)

/** 默认域名只是 IP 的另一种写法，不值得当门面；默认折叠成「拾穗云端」，需要时再展开改 */
const managedServer = computed(() => hasDefaultHost && /(^|\.)sslip\.io$/i.test(serverInput.value.replace(/^https?:\/\//i, '').split('/')[0]))
const editingServer = ref(!managedServer.value)

function useCloudServer() {
  if (!DEFAULT_REMOTE_HOST) return
  serverInput.value = DEFAULT_REMOTE_HOST
  testResult.value = null
  editingServer.value = false
  setApiBase(normalizeApiBase(DEFAULT_REMOTE_HOST))
}

/** 测试连接：只打 /health，不碰认证，能区分「地址错」和「密码错」 */
async function testConnection() {
  const base = normalizeApiBase(serverInput.value)
  if (!base) {
    testResult.value = { ok: false, msg: '先填服务器地址' }
    return
  }
  testing.value = true
  testResult.value = null
  const started = performance.now()
  try {
    const res = await fetch(`${base}/health`, { headers: { 'Cache-Control': 'no-cache' } })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const data = await res.json()
    if (data?.status !== 'ok') throw new Error('返回内容不是拾穗后端')
    const ms = Math.round(performance.now() - started)
    testResult.value = { ok: true, msg: `连接正常（${ms} ms）` }
    // 测通就先存下来，登录时直接用
    setApiBase(base)
  } catch (e) {
    testResult.value = { ok: false, msg: `连不上：${(e as Error).message}` }
  } finally {
    testing.value = false
  }
}

/** 提交中时不要被"已登录"监听劫持跳转，让 submit 自己按 redirect 走。 */
let submitting = false

/**
 * 已登录的人再进 /login（手输地址、旧书签、按返回键）直接送回应用。
 *
 * 故意放在页面里而不是路由守卫里：守卫是同步的，刷新页面那一刻
 * store 里还没有用户；放在这里就能等 bootstrap 把用户捞回来后再判断。
 */
function bounceIfLoggedIn() {
  if (submitting || !auth.isLoggedIn) return
  const redirect = (route.query.redirect as string) || '/today'
  router.replace(redirect)
}

onMounted(bounceIfLoggedIn)
watch(() => auth.isLoggedIn, (yes) => yes && bounceIfLoggedIn())

async function submit() {
  error.value = ''
  if (native) {
    const base = normalizeApiBase(serverInput.value)
    if (!base) {
      error.value = '先填服务器地址（例如 pim.example.com）'
      return
    }
    setApiBase(base)
  }
  if (!email.value.trim() || !password.value) {
    error.value = '账号和密码都要填'
    return
  }
  submitting = true
  try {
    if (mode.value === 'login') {
      await auth.login(email.value.trim(), password.value)
    } else {
      await auth.register(email.value.trim(), password.value, displayName.value.trim() || undefined)
    }
    ElMessage.success(mode.value === 'login' ? '欢迎回来' : '账号已创建')
    const redirect = (route.query.redirect as string) || '/today'
    router.push(redirect)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : (err as Error).message
    submitting = false
  }
}
</script>

<template>
  <div class="auth">
    <aside class="brand-side">
      <ThemeArtwork />
      <div class="brand-row">
        <div class="mark">拾</div>
        <div class="brand-name">拾穗</div>
      </div>
      <h1>随手记下的东西，<br />放在一起会长出线索。</h1>
      <p class="tagline">
        文字、链接、文档、图片，先收进来。<br />
        分类、关联、总结交给后台，你只管用。
      </p>
      <ul class="points">
        <li>记录自动分类打标，可检索、可引用</li>
        <li>文档与图片直接提问，答案带原文出处</li>
        <li>数据按账号隔离，在数据库层就分开</li>
      </ul>
    </aside>

    <main class="form-side">
      <ThemeSwitcher />
      <div class="panel card">
        <div class="tabs" role="tablist">
          <button
            :class="{ on: mode === 'login' }"
            role="tab"
            :aria-selected="mode === 'login'"
            @click="mode = 'login'"
          >
            登录
          </button>
          <button
            :class="{ on: mode === 'register' }"
            role="tab"
            :aria-selected="mode === 'register'"
            @click="mode = 'register'"
          >
            注册
          </button>
        </div>

        <form @submit.prevent="submit">
          <div v-if="native" class="server-field">
            <template v-if="editingServer">
              <span class="field-label">服务器地址<em class="opt">{{ hasDefaultHost ? '一般不用改' : '填你部署的后端地址' }}</em></span>
              <div class="server-row">
                <input
                  v-model="serverInput"
                  type="text"
                  inputmode="url"
                  autocapitalize="off"
                  autocorrect="off"
                  spellcheck="false"
                  placeholder="your-domain.com"
                  autocomplete="off"
                  aria-label="服务器地址"
                />
                <button class="btn server-test" type="button" :disabled="testing" @click="testConnection">
                  {{ testing ? '测试中…' : '测试' }}
                </button>
              </div>
              <small v-if="testResult" :class="testResult.ok ? 'ok' : 'bad'">{{ testResult.msg }}</small>
              <small v-else class="hint">填自建域名即可，协议和 /api 会自动补全</small>
              <button v-if="managedServer" class="link-btn" type="button" @click="editingServer = false">收起</button>
              <button v-else-if="hasDefaultHost" class="link-btn" type="button" @click="useCloudServer">用回拾穗云端</button>
            </template>
            <div v-else class="server-summary">
              <span class="srv-k">连接</span>
              <strong class="srv-v">拾穗云端</strong>
              <button class="link-btn" type="button" @click="editingServer = true">更改</button>
            </div>
          </div>
          <label v-if="mode === 'register'">
            <span>昵称（可选）</span>
            <input v-model="displayName" type="text" placeholder="怎么称呼你" />
          </label>
          <label>
            <span>{{ mode === 'login' ? '邮箱 / 用户名' : '邮箱' }}</span>
            <input
              v-model="email"
              :type="mode === 'login' ? 'text' : 'email'"
              :placeholder="mode === 'login' ? 'admin 或 you@example.com' : 'you@example.com'"
              autocomplete="username"
            />
          </label>
          <label>
            <span>密码</span>
            <input
              v-model="password"
              type="password"
              :placeholder="mode === 'login' ? '输入密码' : '至少 8 位'"
              :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"
            />
          </label>

          <p v-if="error" class="err">{{ error }}</p>

          <button class="btn primary submit" type="submit" :disabled="auth.loading">
            {{ auth.loading ? '稍等…' : mode === 'login' ? '登录' : '创建账号' }}
          </button>
        </form>

        <p class="foot tiny muted">
          数据只属于你自己的账号。所有查询都在数据库层按用户隔离，漏了条件也读不到别人的东西。
        </p>
      </div>
    </main>
  </div>
</template>

<style scoped>
.auth {
  display: grid;
  grid-template-columns: 1.05fr 1fr;
  min-height: 100vh;
}

.brand-side {
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 14px;
  padding: 56px 64px;
  background: var(--forest);
  color: var(--forest-ink);
}
.brand-side::after {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: radial-gradient(620px 420px at 0% 0%, color-mix(in srgb, var(--forest-ink) 9%, transparent), transparent 62%);
}
.brand-row {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 12px;
}
.mark {
  width: 42px;
  height: 42px;
  border-radius: var(--r);
  background: linear-gradient(145deg, var(--gold-soft), var(--gold));
  color: var(--gold-ink);
  display: grid;
  place-items: center;
  font-size: 20px;
  font-weight: 700;
  box-shadow: var(--control-shadow);
}
.brand-name {
  font-size: 17px;
  font-weight: 600;
  letter-spacing: 3px;
}
.brand-side h1 {
  position: relative;
  z-index: 1;
  font-size: 27px;
  line-height: 1.5;
  font-weight: 600;
  margin: 12px 0 0;
  letter-spacing: 0.2px;
}
.tagline {
  position: relative;
  z-index: 1;
  color: var(--sidebar-muted);
  font-size: 13px;
  line-height: 1.9;
  margin: 0;
}
.points {
  position: relative;
  z-index: 1;
  list-style: none;
  margin: 18px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 9px;
  font-size: 12.5px;
  color: var(--sidebar-muted);
}
.points li {
  display: flex;
  gap: 9px;
  align-items: flex-start;
}
.points li::before {
  content: '';
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--gold);
  margin-top: 8px;
  flex-shrink: 0;
}

.form-side {
  display: grid;
  place-items: center;
  padding: 40px 24px;
  background: var(--bg);
}
.panel {
  width: min(360px, 100%);
  padding: 22px;
}
.tabs {
  display: flex;
  gap: 3px;
  margin-bottom: 18px;
  background: var(--surface-2);
  padding: 3px;
  border-radius: var(--r-sm);
}
.tabs button {
  flex: 1;
  border: none;
  background: none;
  padding: 6px;
  border-radius: var(--r-sm);
  font-size: 13px;
  color: var(--muted);
  transition: all 0.12s;
}
.tabs button.on {
  background: var(--surface);
  color: var(--ink);
  box-shadow: var(--control-shadow);
}
label {
  display: block;
  margin-bottom: 12px;
}
label span {
  display: block;
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 5px;
}
.submit {
  width: 100%;
  margin-top: 6px;
  padding: 9px;
}
.err {
  color: var(--danger);
  font-size: 12.5px;
  margin: 4px 0 0;
}

/* ---------- 服务器地址（仅原生壳） ---------- */
.server-field .opt {
  margin-left: 6px;
  padding: 1px 6px;
  border-radius: var(--r-sm);
  background: var(--surface-2);
  color: var(--muted);
  font-size: 10.5px;
  font-style: normal;
  font-weight: 400;
}
.server-row {
  display: flex;
  gap: 8px;
  align-items: stretch;
}
.server-row input {
  flex: 1;
  min-width: 0;
}
.server-test {
  flex-shrink: 0;
  padding: 0 12px;
  font-size: 12.5px;
}
.field-label {
  display: block;
  margin-bottom: 6px;
  font-size: 12.5px;
  color: var(--muted);
}
.server-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 11px 12px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--surface-2);
}
.srv-k {
  font-size: 12px;
  color: var(--muted);
}
.srv-v {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--ink);
}
.link-btn {
  margin-left: auto;
  padding: 6px 4px;
  min-height: 36px;
  border: 0;
  background: none;
  color: var(--green);
  font-size: 12.5px;
  font-family: inherit;
  cursor: pointer;
  border-radius: var(--r-sm);
}
.link-btn:hover {
  background: var(--green-soft);
}
.server-field small {
  display: block;
  margin-top: 5px;
  font-size: 11.5px;
  line-height: 1.5;
}
.server-field small.hint {
  color: var(--muted);
}
.server-field small.ok {
  color: var(--green);
}
.server-field small.bad {
  color: var(--danger);
}
.foot {
  margin: 16px 0 0;
  line-height: 1.7;
}

@media (max-width: 900px) {
  .auth {
    grid-template-columns: 1fr;
  }
  .brand-side {
    padding: 32px 24px;
  }
  .brand-side h1 {
    font-size: 22px;
  }
  .points {
    display: none;
  }
  .form-side {
    padding: 24px 16px 48px;
  }
}
</style>
