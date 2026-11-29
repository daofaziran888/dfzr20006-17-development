/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 演练占用清单：可多选科目、批量确认，再按矿领取场次。 */
export type OccupancyList = {
  id: number
  '清单编号': string
  emergency_plan_id: number
  mine_ids: number[]
  subjects: string[]
  confirmed_subjects: string[]
  status: string
  batch_round: number
  created_at: string
  remark: string
}

export type OccupancySession = {
  id: number
  occupancy_list_id: number
  subject: string
  slot: string
  kind: '共用' | '单独'
  mine_ids: number[]
  status: string
}

export type OccupancyReceipt = {
  id: number
  session_id: number
  mine_id: number
  subject: string
  slot: string
  kind: string
  status: string
  round: number
  drill_record_id?: number
}

export type OccupancyAttendance = {
  mine_name: string
  subject: string
  present: string[]
  absent: string[]
  present_count: number
  absent_count: number
  drill_record_id: number
}

export type TrainingTodo = {
  id: number
  mine_id: number
  mine_name: string
  subject: string
  session_id: number
  trainees: string[]
  trainee_count: number
  status: string
  trainer: string
  arranged_for: string
}

export type OccupancyContinuation = {
  mine_id: number
  mine_name: string
  subject: string
  roster_status: string
  can_continue: boolean
  candidates: { session_id: number; slot: string; kind: string; status: string; blocked_by: string }[]
}

export type OccupancyStatus = {
  ok: boolean
  entry: OccupancyList
  sessions: OccupancySession[]
  subject_sessions: Record<string, { session_id: number; slot: string; kind: string; status: string }[]>
  receipts: OccupancyReceipt[]
  attendance: { mine_id: number; mine_name: string; subject: string; present: string[]; absent: string[]; drill_record_id: number }[]
  training_todos: TrainingTodo[]
  conflicts: { mine_id: number; mine_name: string; slot: string; winner_session_id: number; winner_subject: string }[]
  continuation: OccupancyContinuation[]
  unscheduled: { mine_id: number; mine_name: string; subject: string }[]
  started_receipts: OccupancyReceipt[]
}

export type Roster = {
  id: number
  mine_id: number
  mine_name: string
  status: string
  subjects: string[]
  names: string[]
}
