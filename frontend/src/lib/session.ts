import { useQuery, useQueryClient } from '@tanstack/react-query'
import { auth } from './api'

export const useMe = () => useQuery({ queryKey: ['me'], queryFn: auth.me, staleTime: 60_000 })

export function useSignOut() {
  const client = useQueryClient()
  return async (to = '/') => {
    await auth.logout()
    client.clear()
    location.assign(to)
  }
}
