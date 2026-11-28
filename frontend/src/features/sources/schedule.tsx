import type { Schema } from '@/api/client'

export type Schedule = Schema['SyncOut']['schedule']

export const SCHEDULE_OPTIONS = (
  <>
    <option value="off">Off</option>
    <option value="daily">Daily</option>
    <option value="weekly">Weekly</option>
  </>
)
