import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// jsdom has the <dialog> element but not showModal() or close(). This copies the
// browser behaviour the app relies on: Escape fires a cancelable `cancel`, and
// the dialog closes unless the event is prevented.
const escapeListeners = new WeakMap<HTMLDialogElement, (event: KeyboardEvent) => void>()

HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
  if (this.open) return
  this.setAttribute('open', '')
  const onKeyDown = (event: KeyboardEvent) => {
    // A handler that took the key (preventDefault) keeps the dialog open.
    if (event.key !== 'Escape' || event.defaultPrevented || !this.isConnected) return
    if (this.dispatchEvent(new Event('cancel', { cancelable: true }))) this.close()
  }
  escapeListeners.set(this, onKeyDown)
  document.addEventListener('keydown', onKeyDown)
}

HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
  if (!this.open) return
  this.removeAttribute('open')
  const onKeyDown = escapeListeners.get(this)
  if (onKeyDown) document.removeEventListener('keydown', onKeyDown)
  this.dispatchEvent(new Event('close'))
}

// The e2e sign-in stub keeps its workspace here.
afterEach(() => {
  cleanup()
  window.localStorage.clear()
})
