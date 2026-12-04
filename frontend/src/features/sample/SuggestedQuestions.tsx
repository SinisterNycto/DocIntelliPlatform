import { ArrowUp } from 'lucide-react'
import { Button } from '@/ui/Button'

export type SuggestedQuestionsProps = {
  questions: string[]
  /** Asks one, the same way as a question typed into the box. */
  onAsk: (question: string) => void
}

/** First questions to try, each asked with one press. */
export function SuggestedQuestions({ questions, onAsk }: SuggestedQuestionsProps) {
  return (
    // One question per row, read like questions and not like a cloud of buttons.
    <ul aria-label="Suggested questions" className="mx-auto flex max-w-md flex-col gap-2">
      {questions.map((question) => (
        <li key={question}>
          <Button
            type="button"
            variant="secondary"
            onClick={() => onAsk(question)}
            // A long question wraps on a narrow screen instead of running out of the box.
            className="group w-full rounded-xl text-left whitespace-normal enabled:hover:border-blue enabled:hover:bg-chip [&>span]:w-full [&>span]:justify-between"
          >
            {question}
            {/* The composer's send arrow: pressing it asks this question. */}
            <ArrowUp
              aria-hidden="true"
              className="size-4 shrink-0 text-muted transition-colors duration-150 group-hover:text-blue"
            />
          </Button>
        </li>
      ))}
    </ul>
  )
}
