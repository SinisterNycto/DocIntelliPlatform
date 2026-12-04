import { Button } from '@/ui/Button'

export type SuggestedQuestionsProps = {
  questions: string[]
  /** Asks one, the same way as a question typed into the box. */
  onAsk: (question: string) => void
}

/** First questions to try, each asked with one press. */
export function SuggestedQuestions({ questions, onAsk }: SuggestedQuestionsProps) {
  return (
    <ul aria-label="Suggested questions" className="flex flex-wrap justify-center gap-2">
      {questions.map((question) => (
        <li key={question}>
          <Button
            type="button"
            variant="secondary"
            onClick={() => onAsk(question)}
            // A long question wraps on a narrow screen instead of running out of the box.
            className="whitespace-normal"
          >
            {question}
          </Button>
        </li>
      ))}
    </ul>
  )
}
