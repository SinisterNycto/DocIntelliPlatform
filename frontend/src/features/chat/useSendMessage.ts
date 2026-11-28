// Sends a question and follows its streamed answer, creating the thread first when there is
// none. The turn belongs to one thread: leaving it aborts the stream and drops the turn.
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useApi } from '@/api/client'
import { unwrap } from '@/api/errors'
import { streamAnswer } from '@/api/stream'
import { useAuthToken } from '@/auth/provider'
import type { LiveTurn } from './exchanges'
import { applyEvent, endOfStream, startTurn, type Turn } from './turn'

// Where something belongs: thread `home`, and also the new-thread view while the page is
// still on its way from there to the thread just created.
type Place = { home: string | null; moving: boolean }

type Run = Place & {
  n: number
  turn: Turn
  userMessageId: string | null
  /** What was shown before, put back if this question is never taken. */
  previous: Run | null
}

const here = (place: Place, threadId: string | null) =>
  place.home === threadId || (place.moving && threadId === null)

export function useSendMessage(threadId: string | null) {
  const { projectId = '' } = useParams()
  const navigate = useNavigate()
  const api = useApi()
  const getToken = useAuthToken()
  const client = useQueryClient()
  const [run, setRun] = useState<Run | null>(null)
  const [failure, setFailure] = useState<(Place & { error: unknown }) | null>(null)
  const [keys, setKeys] = useState<ReadonlyMap<string, string>>(new Map())
  const current = useRef<(Place & { controller: AbortController; running: boolean }) | null>(null)
  const count = useRef(0)

  useEffect(() => {
    const active = current.current
    if (active) {
      if (active.home === threadId) {
        // Arrived (or never moved).
        active.moving = false
        setRun((r) => r && { ...r, moving: false })
        setFailure((f) => f && { ...f, moving: false })
        return
      }
      if (active.moving && threadId === null) return
      active.controller.abort()
      current.current = null
    }
    setRun(null)
    setFailure(null)
  }, [threadId])

  useEffect(() => () => current.current?.controller.abort(), [])

  /** Resolves true once an answer has started, false when the question was never taken. */
  const send = useCallback(
    (content: string): Promise<boolean> => {
      if (current.current?.running) return Promise.resolve(false)
      const controller = new AbortController()
      const active = {
        controller,
        running: true,
        home: threadId,
        moving: false,
      }
      current.current = active
      const n = ++count.current
      let turn = startTurn(content)
      let userMessageId: string | null = null

      setFailure(null)
      setRun((r) => ({
        n,
        turn,
        userMessageId,
        home: threadId,
        moving: false,
        previous: r && r.home === threadId ? { ...r, previous: null } : null,
      }))
      const show = () => {
        const { home, moving } = active
        setRun((r) => (r?.n === n ? { ...r, turn, userMessageId, home, moving } : r))
      }
      const refreshThreads = () =>
        void client.invalidateQueries({ queryKey: ['threads', projectId] })

      return new Promise<boolean>((resolve) => {
        let started = false
        const start = () => {
          if (started) return
          started = true
          // The question is stored by now, which also names a new thread.
          refreshThreads()
          resolve(true)
        }

        const follow = async () => {
          try {
            if (active.home === null) {
              const thread = await unwrap(
                api.POST('/api/projects/{project_id}/threads', {
                  params: { path: { project_id: projectId } },
                  body: {},
                }),
              )
              if (controller.signal.aborted) return
              active.home = thread.id
              active.moving = true
              show()
              refreshThreads()
              void navigate(`/app/p/${projectId}/t/${thread.id}`, {
                replace: true,
              })
            }
            const events = streamAnswer({
              token: await getToken(),
              threadId: active.home,
              content,
              signal: controller.signal,
            })
            for await (const event of events) {
              start()
              turn = applyEvent(turn, event)
              if (event.type === 'retrieval') {
                const { message_id, user_message_id } = event.data
                userMessageId = user_message_id
                setKeys((map) => new Map(map).set(message_id, `run-${n}`))
              }
              show()
            }
            start()
            // A dropped connection just ends the events.
            turn = endOfStream(turn)
            show()
          } catch (error) {
            if (controller.signal.aborted || started) return
            setRun((r) => (r?.n === n ? r.previous : r))
            setFailure({ error, home: active.home, moving: active.moving })
          }
        }

        void follow().finally(() => {
          active.running = false
          resolve(started) // no effect once resolved
          if (!started) return
          void client.invalidateQueries({
            queryKey: ['messages', active.home],
          })
          refreshThreads()
        })
      })
    },
    [api, client, getToken, navigate, projectId, threadId],
  )

  const live: LiveTurn | null =
    run && here(run, threadId)
      ? {
          turn: run.turn,
          userMessageId: run.userMessageId,
          key: `run-${run.n}`,
        }
      : null

  return {
    turn: live?.turn ?? null,
    send,
    error: failure && here(failure, threadId) ? failure.error : null,
    live,
    /** Answer id to turn key, for answers written here. */
    keys,
  }
}
