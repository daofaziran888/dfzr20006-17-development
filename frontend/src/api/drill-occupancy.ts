import { request } from './client'
import type {
  ActionResult,
  OccupancyList,
  OccupancyStatus,
  Roster,
  TrainingTodo,
} from '@/data/types'

/** 带 detail 的动作返回：批排/续排/核销需要逐条结果。 */
export type DetailedResult = ActionResult & { detail?: Record<string, unknown> }

async function json<T>(response: Response, fallback: string): Promise<T> {
  if (!response.ok) throw new Error(fallback)
  return (await response.json()) as T
}

export async function listOccupancyLists(): Promise<{ ok: boolean; items: OccupancyList[]; total: number }> {
  return json(await request('/api/drill-occupancy/lists'), '演练占用清单读取失败')
}

export async function createOccupancyList(values: {
  emergency_plan_id: number
  subjects: string[]
  mine_ids?: number[]
  remark?: string
}): Promise<DetailedResult & { entry?: OccupancyList; rejected_subjects?: string[] }> {
  return json(await request('/api/drill-occupancy/lists', {
    method: 'POST',
    body: JSON.stringify(values),
  }), '新增演练占用清单失败')
}

export async function confirmOccupancyList(
  listId: number,
  subjects?: string[],
): Promise<DetailedResult> {
  return json(await request(`/api/drill-occupancy/lists/${listId}/confirm`, {
    method: 'POST',
    body: JSON.stringify(subjects ? { subjects } : {}),
  }), '批量确认失败')
}

export async function loadOccupancyStatus(listId: number): Promise<OccupancyStatus> {
  return json(await request(`/api/drill-occupancy/lists/${listId}/status`), '演练占用清单状态读取失败')
}

export type ScheduleRequest = { mine_id: number; subject: string; slot: string }

export async function scheduleOccupancy(
  listId: number,
  requests: ScheduleRequest[],
): Promise<DetailedResult> {
  return json(await request(`/api/drill-occupancy/lists/${listId}/schedule`, {
    method: 'POST',
    body: JSON.stringify({ requests }),
  }), '批排场次失败')
}

export async function resumeOccupancy(
  listId: number,
  requests?: ScheduleRequest[],
): Promise<DetailedResult> {
  return json(await request(`/api/drill-occupancy/lists/${listId}/resume`, {
    method: 'POST',
    body: JSON.stringify(requests ? { requests } : {}),
  }), '续排场次失败')
}

export async function startSession(
  sessionId: number,
  mineIds?: number[],
): Promise<DetailedResult> {
  return json(await request(`/api/drill-occupancy/sessions/${sessionId}/start`, {
    method: 'POST',
    body: JSON.stringify(mineIds ? { mine_ids: mineIds } : {}),
  }), '开演场次失败')
}

export async function joinSession(sessionId: number, mineId: number): Promise<DetailedResult> {
  return json(await request(`/api/drill-occupancy/sessions/${sessionId}/join`, {
    method: 'POST',
    body: JSON.stringify({ mine_id: mineId }),
  }), '加入共用场次失败')
}

export async function consumeSession(values: {
  session_id: number
  mine_id: number
  present: string[]
  absent: string[]
  score?: string
}): Promise<DetailedResult & { training_todos?: TrainingTodo[] }> {
  return json(await request('/api/drill-occupancy/records/consume', {
    method: 'POST',
    body: JSON.stringify({
      session_id: values.session_id,
      mine_id: values.mine_id,
      present: values.present,
      absent: values.absent,
      '评估得分': values.score ?? '',
    }),
  }), '演练记录核销失败')
}

export async function listRosters(): Promise<{ ok: boolean; items: Roster[]; total: number }> {
  return json(await request('/api/drill-occupancy/rosters'), '参演名册读取失败')
}

export async function confirmRoster(rosterId: number): Promise<DetailedResult> {
  return json(await request(`/api/drill-occupancy/rosters/${rosterId}/confirm`, {
    method: 'POST',
    body: JSON.stringify({}),
  }), '参演名册确认失败')
}

export async function listTrainingTodos(): Promise<{ ok: boolean; items: TrainingTodo[]; total: number }> {
  return json(await request('/api/drill-occupancy/training-todos'), '安全培训待办读取失败')
}

export async function arrangeTraining(
  todoId: number,
  trainer: string,
  arrangedFor: string,
  mineId: number,
  subject: string,
): Promise<DetailedResult> {
  return json(await request(`/api/drill-occupancy/training-todos/${todoId}/arrange`, {
    method: 'POST',
    body: JSON.stringify({ trainer, arranged_for: arrangedFor, mine_id: mineId, subject }),
  }), '补训安排失败')
}
