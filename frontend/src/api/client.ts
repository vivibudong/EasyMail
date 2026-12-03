import axios from 'axios'
import { apiBase } from '@/config'

export interface ApiResponse<T> {
  success: boolean
  message: string
  data: T
}

export const apiClient = axios.create({
  baseURL: apiBase,
  withCredentials: true,
})

apiClient.interceptors.request.use((request) => {
  request.headers['X-EasyMail'] = '1'
  return request
})

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('easymail-token')
    }
    return Promise.reject(error)
  },
)
