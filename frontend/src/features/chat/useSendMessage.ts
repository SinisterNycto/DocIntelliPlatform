// Sends a question and follows its streamed answer, creating the thread first when there is
// none. The turn belongs to one thread: leaving it aborts the stream and drops the turn.
import { useQueryClient, type InfiniteData } from '@tanstack/react-query'
import { useCallback, useContext, useEffect, useRef, useState } from 'react'
import { UNSAFE_DataRouterContext as DataRouter, useNavigate, useParams } from 'react-router-dom'
import { useApi, type Schema } from '@/api/client'
import { unwrap } from '@/api/errors'
import { streamAnswer } from '@/api/stream'
import { useAuthToken } from '@/auth/provider'
import type { LiveTurn } from './exchanges'
import { applyEvent, endOfStream, startTurn } from './turn'

// Where something belongs: thread `home`, and also the new-thread view while the page is
// still on its way from there to the thread just created.
type Place = { home: string | null; moving: boolean }

type Run = Place &
  LiveTurn & {
    /** Finished turns before this one, whose answers the history may not have yet. */
    earlier: LiveTurn[]
    /** What was shown before, put back if this question is never taken. */
    previous: Run | null
  }

const liveTurn = ({ turn, userMessageId, key, sentAt, seen }: Run): LiveTurn => ({
  turn,
  userMessageId,
  key,
  sentAt,
  seen,
})

const withKey = (map: ReadonlyMap<string, string>, id: string, key: string) =>
  map.get(id) === key ? map : new Map(map).set(id, key)

const here = (place: Place, threadId: string | null) =>
  place.home === threadId || (place.moving && threadId === null)

export function useSendMessage(threadId: string | null) {
  const { projectId = '' } = useParams()
  const navigate = useNavigate()
  const { router } = useContext(DataRouter)!
  const api = useApi()
  const getToken = useAuthToken()
  const client = useQueryClient()
  const [run, setRun] = useState<Run | null>(null)
  const [failure, setFailure] = useState<(Place & { error: unknown }) | null>(null)
  const [keys, setKeys] = useState<ReadonlyMap<string, string>>(new Map())
  const current = useRef<(Place & { controller: AbortController; running: boolean }) | null>(null)
  const count = useRef(0)
  const [conversation, setConversation] = useState(0)
  const at = useRef(threadId)

  useEffect(() => {
    const switched = at.current !== threadId
    at.current = threadId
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
    // Not reached on the move to a thread just created: that is the same conversation.
    if (switched) setConversation((c) => c + 1)
  }, [threadId])

  useEffect(() => () => current.current?.controller.abort(), [])

  /** Resolves true once the server has taken the question, false when it never did. */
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
      // Where the router is, or is on its way to. It moves before React renders the new
      // page, so `threadId` and the effect that aborts can be behind the reader.
      const path = () => (router.state.navigation.location ?? router.state.location).pathname
      const from = path()
      let turn = startTurn(content)
      let userMessageId: string | null = null

      const key = `run-${n}`
      const sentAt = Date.now()
      const cached =
        threadId === null
          ? null
          : client.getQueryData<InfiniteData<Schema['MessagePage']>>(['messages', threadId])
      // A thread not created yet has no messages; one not read yet has unknown ones.
      const known =
        cached === undefined ? null : (cached?.pages.flatMap((p) => p.items.map((m) => m.id)) ?? [])

      setFailure(null)
      setRun((r) => {
        const before = r && r.home === threadId ? r : null
        const finished = before ? [...before.earlier] : []
        // Only an answer with an id can be matched with its stored copy later.
        if (before?.turn.messageId) finished.push(liveTurn(before))
        const seen = known && new Set(known)
        for (const { turn: t, userMessageId: id } of finished) {
          if (t.messageId) seen?.add(t.messageId)
          if (id) seen?.add(id)
        }
        // Those the history has are its to show now. Kept, they would come back at the end
        // once newer messages pushed them out of the loaded pages.
        const earlier = finished.filter(
          ({ turn: t }) => !(t.messageId && known?.includes(t.messageId)),
        )
        return {
          turn,
          userMessageId,
          key,
          sentAt,
          seen,
          home: threadId,
          moving: false,
          earlier,
          previous: before && { ...before, previous: null },
        }
      })
      const show = () => {
        const { home, moving } = active
        setRun((r) => (r?.key === key ? { ...r, turn, userMessageId, home, moving } : r))
      }
      const refreshThreads = () =>
        void client.invalidateQueries({ queryKey: ['threads', projectId] })

      return new Promise<boolean>((resolve) => {
        let taken = false
        const take = () => {
          taken = true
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
              // The reader may have left: they are not to be pulled to the new thread.
              if (controller.signal.aborted || path() !== from) {
                controller.abort()
                return
              }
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
              onOpen: take,
            })
            let first = true
            for await (const event of events) {
              // The question is stored by now, which also names a new thread.
              if (first) refreshThreads()
              first = false
              turn = applyEvent(turn, event)
              if (event.type === 'retrieval') userMessageId = event.data.user_message_id
              const { messageId } = turn
              if (messageId) setKeys((map) => withKey(map, messageId, key))
              show()
            }
            // A dropped connection just ends the events.
            turn = endOfStream(turn)
            show()
          } catch (error) {
            if (controller.signal.aborted || taken) return
            setRun((r) => (r?.key === key ? r.previous : r))
            setFailure({ error, home: active.home, moving: active.moving })
          }
        }

        void follow().finally(() => {
          active.running = false
          resolve(taken) // no effect once resolved
          if (!taken) return
          void client.invalidateQueries({
            queryKey: ['messages', active.home],
          })
          refreshThreads()
        })
      })
    },
    [api, client, getToken, navigate, projectId, router, threadId],
  )

  const shown = run && here(run, threadId) ? run : null

  return {
    turn: shown?.turn ?? null,
    send,
    error: failure && here(failure, threadId) ? failure.error : null,
    /** The turns written here that the page shows beside the history, oldest first. */
    turns: shown ? [...shown.earlier, liveTurn(shown)] : [],
    /** Answer id to turn key, for answers written here. */
    keys,
    /** Changes when the reader moves to another thread (not when a new one is created). */
    conversation,
  }
}
