import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { fetchMe, login as loginRequest, logout as logoutRequest } from '@/api/auth'
import { useDashboardStore } from '@/stores/dashboard'
import type { AuthUser } from '@/types'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<AuthUser | null>(null)
  const ready = ref(false)

  // Clean up any legacy localStorage JWT left over from older versions
  localStorage.removeItem('easymail-token')

  const isAuthenticated = computed(() => Boolean(user.value))

  async function initialize() {
    try {
      const response = await fetchMe()
      user.value = response.data.user
    } catch {
      user.value = null
    } finally {
      ready.value = true
    }
  }

  async function login(email: string, password: string) {
    const response = await loginRequest(email, password)
    setSession('', response.data.user)
  }

  function setSession(_nextToken: string, nextUser: AuthUser) {
    user.value = nextUser
    localStorage.removeItem('easymail-token')
  }

  async function logout() {
    try {
      await logoutRequest()
    } catch {
      // Clear local session state even if server call fails
    }
    user.value = null
    localStorage.removeItem('easymail-token')
    useDashboardStore().reset()
  }

  return {
    user,
    ready,
    isAuthenticated,
    initialize,
    login,
    setSession,
    logout,
  }
})
