import { Link } from 'react-router-dom'
import { buttonShape } from '@/ui/Button'
import { cn } from '@/ui/cn'
import { Standalone } from '@/ui/Standalone'
import { useTitle } from '@/ui/useTitle'

export default function NotFound() {
  useTitle('Page not found')
  return (
    <Standalone>
      <h1 className="text-[1.625rem] leading-[1.15] font-extrabold tracking-[-0.025em]">
        Page not found
      </h1>
      <p className="mt-2 text-muted">There is nothing at this address.</p>
      <Link to="/" className={cn(buttonShape, 'mt-5 bg-blue text-white hover:brightness-90')}>
        Go to the home page
      </Link>
    </Standalone>
  )
}
