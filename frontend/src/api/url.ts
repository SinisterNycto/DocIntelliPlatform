// The API's address, on its own so that code which must not load Clerk can import it.

// The local backend is only a default for development and the e2e build: a production
// build without VITE_API_URL must not send tokens to the visitor's own machine, so it
// uses the page's origin. `||`, so an empty value from .env.example counts as unset.
// Trailing slashes are dropped: every path starts with `/`, and `https://host/` + `/api`
// would give `//api`.
const local = import.meta.env.DEV || import.meta.env.MODE === 'e2e'
export const API_URL: string = (
  import.meta.env.VITE_API_URL || (local ? 'http://localhost:8000' : window.location.origin)
).replace(/\/+$/, '')
