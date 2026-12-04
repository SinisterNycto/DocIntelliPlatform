import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { useApi } from '@/api/client'
import { unwrap } from '@/api/errors'
import { errorMessage, type Message } from '@/ui/Announcement'
import { Button } from '@/ui/Button'
import { SAMPLE_FAILED, SAMPLE_PROJECT, SAMPLE_SOURCE, type SampleState } from './sample'

export type SampleDocsButtonProps = {
  /** The project could not be made: the page says why. */
  onError: (message: Message) => void
  /** Pressed: an earlier message on the page is out of date. */
  onStart?: () => void
}

/** Makes the sample project with the HTTPX docs as its source, then opens its sources. */
export function SampleDocsButton({ onError, onStart }: SampleDocsButtonProps) {
  const api = useApi()
  const client = useQueryClient()
  const navigate = useNavigate()
  // Set at the press itself: `isPending` reaches the button only on the next render.
  const started = useRef(false)

  const add = useMutation({
    mutationFn: async () => {
      const project = await unwrap(api.POST('/api/projects', { body: SAMPLE_PROJECT }))
      try {
        await unwrap(
          api.POST('/api/projects/{project_id}/sources', {
            params: { path: { project_id: project.id } },
            body: SAMPLE_SOURCE,
          }),
        )
        return { project, failure: null }
      } catch (failure) {
        // The project exists either way; its Sources page says what went wrong.
        return { project, failure }
      }
    },
    // Not awaited: the list read again would replace this button before the move below.
    onSuccess: () => void client.invalidateQueries({ queryKey: ['projects'], exact: true }),
    onSettled: () => void (started.current = false),
  })

  const start = () => {
    if (started.current) return
    started.current = true
    onStart?.()
    add.mutate(undefined, {
      // Neither runs if the reader has left the page, so nobody is moved around.
      onSuccess: ({ project, failure }) => {
        const state: SampleState | null = failure
          ? { notice: errorMessage(failure, SAMPLE_FAILED) }
          : null
        void navigate(`/app/p/${project.id}/sources`, { state })
      },
      onError: (error) => onError(errorMessage(error, SAMPLE_FAILED)),
    })
  }

  return (
    <Button type="button" variant="secondary" busy={add.isPending} onClick={start}>
      Try it with sample docs
    </Button>
  )
}
