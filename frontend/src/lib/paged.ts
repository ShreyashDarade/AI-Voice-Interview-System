import { keepPreviousData, useInfiniteQuery } from '@tanstack/react-query'
import { api } from './api'
import type { Page } from './types'

/** A list that comes in pages of 100 and grows with "Show more". `path` ends in its own query string. */
export function usePaged<T>(key: unknown[], path: string, every?: (rows: T[]) => number) {
  const q = useInfiniteQuery({
    queryKey: key, initialPageParam: 1, placeholderData: keepPreviousData,
    queryFn: ({ pageParam }) => api.get<Page<T>>(`${path}&page=${pageParam}&page_size=100`),
    getNextPageParam: (last, pages) => (last.next ? pages.length + 1 : undefined),
    refetchInterval: every ? (s) => every(s.state.data?.pages.flatMap((p) => p.results) ?? []) : false,
  })
  return { ...q, rows: q.data?.pages.flatMap((p) => p.results), count: q.data?.pages[0]?.count ?? 0 }
}
