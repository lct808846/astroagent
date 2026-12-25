import { computed } from 'vue'
import { apiUrl, request } from './index'
import { sessionFetch } from '../session-http'
import { useI18n } from '../stores/locale'
import type { components } from '../types/generated'

export type Inspection = components['schemas']['Inspection']
export type Book = Inspection['book']
export type Classification = Pick<Book, 'kind' | 'subjects'>
export type Filters = { subject: string; kind: string; fmt: '' | 'pdf' | 'epub' }
export type LibraryFile = Omit<components['schemas']['LibraryFile'], 'identifier'> & {
  identifier?: string
  evidence?: Record<string, string>
  vocabulary?: string
}
export type Edition = components['schemas']['EditionDetail']
export type Submission = components['schemas']['Submission']
export type PrivateFiles = components['schemas']['PrivateFiles']
export type Listing<T> = { items: T[]; has_more: boolean }
export type Availability = components['schemas']['LibraryStatus']
export const root = '/api/v1/library'
export const personal = '/api/v1/literature'
export const management = '/api/v1/admin/library'
export const libraryStatus = () => request<Availability>(root + '/status')
export const emptyFilters = (): Filters => ({ subject: '', kind: '', fmt: '' })

export async function sendFile<T>(path: string, file: File, data?: unknown) {
  const body = new FormData()
  body.append('file', file)
  if (data) body.append('data', JSON.stringify(data))
  const response = await sessionFetch(apiUrl(path), { method: 'POST', body })
  const result = await response.json()
  if (!response.ok) throw new Error(result.error?.message || response.statusText)
  return result as T
}

export function useBookLabels() {
  const { bi } = useI18n()
  const subjects = computed<Record<string, string>>(() => ({
    medicine: bi('医学', 'Medicine'),
    'medicine.imaging': bi('医学影像学', 'Medical imaging'),
    biology: bi('生命科学', 'Life sciences'),
    astronomy: bi('天文学', 'Astronomy'),
    'astronomy.stellar': bi('恒星天文学', 'Stellar astronomy'),
    physics: bi('物理学', 'Physics'),
    math: bi('数学', 'Mathematics'),
    statistics: bi('统计学', 'Statistics'),
    computing: bi('计算机科学', 'Computer science'),
    'computing.data': bi('大数据技术', 'Big data'),
    engineering: bi('工程学', 'Engineering'),
    agriculture: bi('农学', 'Agriculture'),
    humanities: bi('人文与社会科学', 'Humanities & social sciences'),
  }))
  const kinds = computed<Record<string, string>>(() => ({
    article: bi('期刊文章', 'Journal article'), issue: bi('期刊整期', 'Journal issue'),
    book: bi('图书', 'Book'), chapter: bi('图书章节', 'Book chapter'),
    conference: bi('会议论文', 'Conference paper'), preprint: bi('预印本', 'Preprint'),
    thesis: bi('学位论文', 'Thesis'), report: bi('技术报告', 'Technical report'),
    guideline: bi('指南', 'Guideline'), standard: bi('标准', 'Standard'),
  }))
  const options = (labels: Record<string, string>, all: string) =>
    Object.entries({ '': all, ...labels }).map(([value, label]) => ({ value, label }))
  return { subjects, kinds, options }
}
