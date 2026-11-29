import { useEffect } from 'react'

/** Names the page in the tab and the history: "Eval results · DocIntelli". */
export function useTitle(page: string) {
  useEffect(() => {
    document.title = `${page} · DocIntelli`
  }, [page])
}
