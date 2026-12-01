import type { RouteObject } from 'react-router-dom'
import Landing from './pages/Landing'
import NotFound from './pages/NotFound'
import { RouteError, RouteLoading } from './pages/RouteStates'

// Signed-in and sign-in pages are lazy: public routes must not load Clerk.
const authLayout = async () => ({ Component: (await import('./auth/AuthLayout')).default })
const signIn = async () => ({ Component: (await import('./pages/SignIn')).default })
const projects = async () => ({ Component: (await import('./pages/Projects')).default })
const workspace = async () => ({ Component: (await import('./pages/Workspace')).default })
const sources = async () => ({ Component: (await import('./pages/Sources')).default })
const tools = async () => ({ Component: (await import('./pages/ConnectTools')).default })
const activity = async () => ({ Component: (await import('./pages/Activity')).default })

export const routes: RouteObject[] = [
  {
    ErrorBoundary: RouteError,
    HydrateFallback: RouteLoading,
    children: [
      { path: '/', Component: Landing },
      { path: '/sign-in/*', lazy: signIn },
      {
        path: '/app',
        lazy: authLayout,
        children: [
          { index: true, lazy: projects },
          { path: 'p/:projectId', lazy: workspace },
          { path: 'p/:projectId/t/:threadId', lazy: workspace },
          { path: 'p/:projectId/sources', lazy: sources },
          { path: 'tools', lazy: tools },
          { path: 'activity', lazy: activity },
        ],
      },
      { path: '*', Component: NotFound },
    ],
  },
]
