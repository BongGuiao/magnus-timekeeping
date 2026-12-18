import { AxiosError } from 'axios'
import { apiClient } from './apiClient'

export type AuditSortDirection = 'asc' | 'desc'

export async function downloadAuditCsv(
  path: string, params: Record<string, string | undefined>, filename: string,
): Promise<void> {
  try {
    const response = await apiClient.get<Blob>(path, { params, responseType: 'blob' })
    const contentType = response.headers['content-type']
    if (typeof contentType !== 'string' || !contentType.startsWith('text/csv')) {
      throw new Error('The audit server did not return a CSV file.')
    }
    const url = URL.createObjectURL(response.data)
    let link: HTMLAnchorElement | undefined
    try {
      link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
    } finally {
      link?.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    }
  } catch (cause) {
    if (cause instanceof AxiosError) {
      const data: unknown = cause.response?.data
      if (data instanceof Blob) {
        let body: unknown
        try { body = JSON.parse(await data.text()) }
        catch (error) { if (!(error instanceof SyntaxError)) throw error }
        if (body && typeof body === 'object' && 'detail' in body && typeof body.detail === 'string') {
          throw new Error(body.detail)
        }
      }
      throw new Error('Could not export audit records. Check your access and connection, then try again.')
    }
    throw cause
  }
}
