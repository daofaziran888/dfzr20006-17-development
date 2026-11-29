<template>
  <section class="page drill-occupancy" data-module="drill_occupancy">
    <header class="page-head">
      <div>
        <h2>演练占用清单</h2>
        <p class="page-desc">
          从已审核应急预案批排演练科目：多选科目批量确认，各矿按必演科目与可用时段领取场次，
          演练记录核销实际执行，缺席同步安全培训待办。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="occ-open-create" type="button" @click="openCreate">
          新增占用清单
        </button>
        <button class="btn" data-testid="occ-refresh" type="button" @click="reloadAll">刷新</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" data-testid="occ-error">{{ errorMessage }}</p>
    <p v-if="notice" class="occ-notice" data-testid="occ-notice">{{ notice }}</p>

    <div class="occ-layout">
      <aside class="occ-side">
        <h3>占用清单</h3>
        <button
          v-for="item in lists"
          :key="item.id"
          class="occ-list-item"
          :class="{ active: item.id === activeListId }"
          :data-testid="`occ-list-${item.id}`"
          type="button"
          @click="selectList(item.id)"
        >
          <strong>{{ item['清单编号'] }}</strong>
          <span>{{ item.status }} · 批次 {{ item.batch_round }}</span>
          <small>{{ item.subjects.join('、') }}</small>
        </button>
        <p v-if="!lists.length" class="empty-state">暂无演练占用清单</p>

        <h3>参演名册</h3>
        <div v-for="roster in rosters" :key="roster.id" class="occ-roster">
          <span>{{ roster.mine_name }} · {{ roster.status }}</span>
          <small>{{ roster.names.join('、') }}</small>
          <button
            v-if="roster.status !== '已确认'"
            class="link"
            type="button"
            :data-testid="`occ-confirm-roster-${roster.id}`"
            @click="onConfirmRoster(roster.id)"
          >
            确认名册
          </button>
        </div>
      </aside>

      <div v-if="status" class="occ-main">
        <div class="stat-row">
          <article class="stat-card">
            <span class="stat-label">清单状态</span>
            <strong class="stat-value" data-testid="occ-status">{{ status.entry.status }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">场次</span>
            <strong class="stat-value">{{ status.sessions.length }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">回执</span>
            <strong class="stat-value">{{ status.receipts.length }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">待补训</span>
            <strong class="stat-value">{{ openTodoCount }}</strong>
          </article>
        </div>

        <div class="page-actions occ-toolbar">
          <button
            class="btn"
            data-testid="occ-confirm-list"
            type="button"
            :disabled="status.entry.status !== '草稿'"
            @click="confirmList"
          >
            批量确认科目
          </button>
          <button class="btn" data-testid="occ-resume" type="button" @click="resume">续排未安排科目</button>
        </div>

        <h3>场次与领取</h3>
        <table class="data-table">
          <thead>
            <tr>
              <th>场次</th>
              <th>科目</th>
              <th>时段</th>
              <th>类型</th>
              <th>矿山</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="session in status.sessions"
              :key="session.id"
              :data-testid="`occ-session-${session.id}`"
            >
              <td>{{ session.id }}</td>
              <td>{{ session.subject }}</td>
              <td>{{ session.slot }}</td>
              <td>{{ session.kind }}</td>
              <td>{{ mineNames(session.mine_ids) }}</td>
              <td>{{ session.status }}</td>
              <td class="row-actions">
                <button
                  class="link"
                  type="button"
                  :data-testid="`occ-start-${session.id}`"
                  @click="startSession(session.id)"
                >
                  开演
                </button>
                <button
                  class="link"
                  type="button"
                  :data-testid="`occ-join-${session.id}`"
                  @click="joinSessionAction(session)"
                >
                  名册后加入
                </button>
                <button
                  class="link"
                  type="button"
                  :data-testid="`occ-consume-${session.id}`"
                  @click="openConsume(session)"
                >
                  核销
                </button>
              </td>
            </tr>
            <tr v-if="!status.sessions.length">
              <td colspan="7" class="empty-state">尚未生成场次，请先批量确认科目</td>
            </tr>
          </tbody>
        </table>

        <h3>批排场次</h3>
        <div class="occ-schedule">
          <label>
            <span>矿山</span>
            <select v-model.number="draft.mine_id" data-testid="occ-draft-mine">
              <option v-for="mine in coveredMines" :key="mine.id" :value="mine.id">{{ mine.name }}</option>
            </select>
          </label>
          <label>
            <span>科目</span>
            <select v-model="draft.subject" data-testid="occ-draft-subject">
              <option v-for="subject in status.entry.confirmed_subjects" :key="subject" :value="subject">
                {{ subject }}
              </option>
            </select>
          </label>
          <label>
            <span>时段</span>
            <select v-model="draft.slot" data-testid="occ-draft-slot">
              <option v-for="slot in slotOptions" :key="slot" :value="slot">{{ slot }}</option>
            </select>
          </label>
          <button class="btn primary" data-testid="occ-add-request" type="button" @click="addRequest">
            加入批排
          </button>
        </div>
        <table v-if="pendingRequests.length" class="data-table">
          <thead>
            <tr><th>矿山</th><th>科目</th><th>时段</th><th>移除</th></tr>
          </thead>
          <tbody>
            <tr v-for="(request, index) in pendingRequests" :key="index">
              <td>{{ mineNames([request.mine_id]) }}</td>
              <td>{{ request.subject }}</td>
              <td>{{ request.slot }}</td>
              <td><button class="link" type="button" @click="pendingRequests.splice(index, 1)">移除</button></td>
            </tr>
          </tbody>
        </table>
        <div class="page-actions">
          <button
            class="btn primary"
            data-testid="occ-submit-schedule"
            type="button"
            :disabled="!pendingRequests.length"
            @click="submitSchedule"
          >
            提交批排
          </button>
        </div>
        <ul v-if="scheduleResults.length" class="occ-results" data-testid="occ-schedule-results">
          <li v-for="(item, index) in scheduleResults" :key="index">
            <strong>{{ item.mineName }} · {{ item.subject }}</strong>
            <span :class="item.ok ? 'ok-text' : 'error-text'">{{ item.message }}</span>
          </li>
        </ul>

        <h3>分矿回执</h3>
        <table class="data-table">
          <thead>
            <tr><th>回执</th><th>矿山</th><th>科目</th><th>时段</th><th>批次</th><th>状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="receipt in status.receipts" :key="receipt.id" :data-testid="`occ-receipt-${receipt.id}`">
              <td>{{ receipt.id }}</td>
              <td>{{ mineNames([receipt.mine_id]) }}</td>
              <td>{{ receipt.subject }}</td>
              <td>{{ receipt.slot }}</td>
              <td>{{ receipt.round }}</td>
              <td>{{ receipt.status }}</td>
            </tr>
            <tr v-if="!status.receipts.length">
              <td colspan="6" class="empty-state">暂无领取回执</td>
            </tr>
          </tbody>
        </table>

        <h3>分矿参演核对</h3>
        <table class="data-table" data-testid="occ-attendance">
          <thead>
            <tr><th>矿山</th><th>科目</th><th>参演</th><th>缺席</th><th>演练记录</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in status.attendance" :key="`${item.drill_record_id}-${item.mine_id}`">
              <td>{{ item.mine_name }}</td>
              <td>{{ item.subject }}</td>
              <td>{{ item.present.join('、') || '—' }}（{{ item.present.length }}）</td>
              <td>{{ item.absent.join('、') || '—' }}（{{ item.absent.length }}）</td>
              <td>{{ item.drill_record_id }}</td>
            </tr>
            <tr v-if="!status.attendance.length">
              <td colspan="5" class="empty-state">尚未核销</td>
            </tr>
          </tbody>
        </table>

        <h3>续排候选</h3>
        <table v-if="status.continuation.length" class="data-table">
          <thead>
            <tr><th>矿山</th><th>科目</th><th>名册</th><th>候选时段</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in status.continuation" :key="`${item.mine_id}-${item.subject}`">
              <td>{{ item.mine_name }}</td>
              <td>{{ item.subject }}</td>
              <td>{{ item.roster_status }}</td>
              <td>
                <span v-for="candidate in item.candidates" :key="candidate.session_id" class="occ-chip">
                  {{ candidate.slot }}
                  <template v-if="candidate.blocked_by">（被 {{ candidate.blocked_by }} 占用）</template>
                </span>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else class="empty-state">没有待续排科目</p>

        <h3>安全培训待办</h3>
        <table class="data-table" data-testid="occ-todos">
          <thead>
            <tr><th>矿山</th><th>科目</th><th>缺席人员</th><th>状态</th><th>培训员 / 安排</th></tr>
          </thead>
          <tbody>
            <tr v-for="todo in status.training_todos" :key="todo.id" :data-testid="`occ-todo-${todo.id}`">
              <td>{{ todo.mine_name }}</td>
              <td>{{ todo.subject }}</td>
              <td>{{ todo.trainees.join('、') }}</td>
              <td>{{ todo.status }}</td>
              <td>
                <template v-if="todo.status === '已安排'">
                  {{ todo.trainer }} · {{ todo.arranged_for }}
                </template>
                <template v-else>
                  <input v-model="todoDrafts[todo.id]" placeholder="培训员" />
                  <input v-model="todoDates[todo.id]" placeholder="补训时间" />
                  <button
                    class="link"
                    type="button"
                    :data-testid="`occ-arrange-${todo.id}`"
                    @click="arrange(todo)"
                  >
                    安排补训
                  </button>
                </template>
              </td>
            </tr>
            <tr v-if="!status.training_todos.length">
              <td colspan="5" class="empty-state">暂无补训待办</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="empty-state">请选择或新增一份演练占用清单</p>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="occ-create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>新增演练占用清单</h3>
        <label class="create-field">
          <span>应急预案（仅已确认）</span>
          <select v-model.number="createForm.planId" data-testid="occ-plan" @change="syncPlanCoverage">
            <option v-for="plan in confirmedPlans" :key="plan.id" :value="plan.id">
              {{ plan['登记编号'] }} · {{ plan['预案类型'] }}
            </option>
          </select>
        </label>
        <div class="create-field">
          <span>演练科目（可多选，仅列出当前预案覆盖范围）</span>
          <span class="occ-checks">
            <label v-for="subject in createForm.subjects" :key="subject">
              <input v-model="createForm.selected" type="checkbox" :value="subject" /> {{ subject }}
            </label>
          </span>
        </div>
        <div class="create-field">
          <span>参演矿山（可多选）</span>
          <span class="occ-checks">
            <label v-for="mine in createForm.mines" :key="mine.id">
              <input v-model="createForm.selectedMines" type="checkbox" :value="mine.id" /> {{ mine.name }}
            </label>
          </span>
        </div>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="occ-submit-create" type="submit">确认新增</button>
        </div>
      </form>
    </div>

    <div v-if="consumeTarget" class="modal-backdrop" data-testid="occ-consume-modal">
      <form class="modal" @submit.prevent="submitConsume">
        <h3>核销场次 {{ consumeTarget.id }} · {{ consumeTarget.subject }} · {{ consumeTarget.slot }}</h3>
        <label class="create-field">
          <span>矿山</span>
          <select v-model.number="consumeForm.mineId" data-testid="occ-consume-mine">
            <option v-for="mineId in consumeTarget.mine_ids" :key="mineId" :value="mineId">
              {{ mineNames([mineId]) }}
            </option>
          </select>
        </label>
        <label class="create-field">
          <span>参演人员（顿号分隔）</span>
          <input v-model="consumeForm.present" data-testid="occ-consume-present" placeholder="张甲、李甲" />
        </label>
        <label class="create-field">
          <span>缺席人员（顿号分隔，缺席转培训待办）</span>
          <input v-model="consumeForm.absent" data-testid="occ-consume-absent" placeholder="赵甲" />
        </label>
        <label class="create-field">
          <span>评估得分</span>
          <input v-model="consumeForm.score" placeholder="85" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="consumeTarget = null">取消</button>
          <button class="btn primary" data-testid="occ-submit-consume" type="submit">确认核销</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { fetchJson } from '@/api/client'
import {
  arrangeTraining,
  confirmOccupancyList,
  confirmRoster,
  consumeSession as consumeSessionApi,
  createOccupancyList,
  joinSession,
  listOccupancyLists,
  listRosters,
  loadOccupancyStatus,
  resumeOccupancy,
  scheduleOccupancy,
  startSession as startSessionApi,
  type ScheduleRequest,
} from '@/api/drill-occupancy'
import type {
  EntryRow,
  OccupancyList,
  OccupancySession,
  OccupancyStatus,
  Roster,
  TrainingTodo,
} from '@/data/types'

type PlanRow = EntryRow & { '预案类型': string; '登记编号': string }
type MineOption = { id: number; name: string }

const lists = ref<OccupancyList[]>([])
const rosters = ref<Roster[]>([])
const plans = ref<PlanRow[]>([])
const mineOptions = ref<MineOption[]>([])
const activeListId = ref<number | null>(null)
const status = ref<OccupancyStatus | null>(null)
const errorMessage = ref('')
const notice = ref('')
const pendingRequests = ref<ScheduleRequest[]>([])
const scheduleResults = ref<{ mineName: string; subject: string; ok: boolean; message: string }[]>([])
const todoDrafts = reactive<Record<number, string>>({})
const todoDates = reactive<Record<number, string>>({})

const draft = reactive({ mine_id: 0, subject: '', slot: '' })
const createForm = reactive({
  planId: 0,
  subjects: [] as string[],
  selected: [] as string[],
  mines: [] as MineOption[],
  selectedMines: [] as number[],
})
const showCreate = ref(false)
const consumeTarget = ref<OccupancySession | null>(null)
const consumeForm = reactive({ mineId: 0, present: '', absent: '', score: '' })

const confirmedPlans = computed(() => plans.value.filter((plan) => plan.status === '已确认'))
const openTodoCount = computed(
  () => (status.value?.training_todos ?? []).filter((todo) => todo.status !== '已安排').length,
)
const coveredMines = computed(() => {
  const mineIds = status.value?.entry.mine_ids ?? []
  return mineOptions.value.filter((mine) => mineIds.includes(mine.id))
})
const slotOptions = computed(() => {
  const slots: string[] = []
  for (const session of status.value?.sessions ?? []) {
    if (session.subject === draft.subject && !slots.includes(session.slot)) slots.push(session.slot)
  }
  return slots
})

function mineNames(mineIds: number[]): string {
  return mineIds
    .map((mineId) => mineOptions.value.find((mine) => mine.id === mineId)?.name ?? `矿山${mineId}`)
    .join('、')
}

function setError(error: unknown, fallback: string) {
  errorMessage.value = error instanceof Error ? error.message : fallback
}

function coverageOf(plan: PlanRow | undefined): { subjects: string[]; mineIds: number[] } {
  if (!plan) return { subjects: [], mineIds: [] }
  const raw = plan['演练科目']
  const subjects = Array.isArray(raw) ? raw.map(String) : []
  const rawMines = plan['覆盖矿山']
  const mineIds = Array.isArray(rawMines) ? rawMines.map(Number) : []
  return { subjects, mineIds }
}

async function reloadAll() {
  errorMessage.value = ''
  try {
    const [listPayload, rosterPayload, minePayload, planPayload] = await Promise.all([
      listOccupancyLists(),
      listRosters(),
      fetchJson<{ items: EntryRow[] }>('/api/mine_register?size=200'),
      fetchJson<{ items: PlanRow[] }>('/api/emergency_plan?size=200'),
    ])
    lists.value = listPayload.items
    rosters.value = rosterPayload.items
    mineOptions.value = minePayload.items.map((row) => ({
      id: Number(row.id),
      name: String(row['矿山名称']),
    }))
    plans.value = planPayload.items
    if (activeListId.value !== null) {
      await loadStatus(activeListId.value)
    } else if (lists.value.length) {
      await selectList(lists.value[0].id)
    }
  } catch (error) {
    setError(error, '演练占用清单读取失败')
  }
}

async function loadStatus(listId: number) {
  const payload = await loadOccupancyStatus(listId)
  status.value = payload
  if (draft.subject && !payload.entry.confirmed_subjects.includes(draft.subject)) {
    draft.subject = payload.entry.confirmed_subjects[0] ?? ''
  }
  if (!draft.subject) draft.subject = payload.entry.confirmed_subjects[0] ?? ''
  const mines = coveredMines.value
  if (!draft.mine_id && mines.length) draft.mine_id = mines[0].id
  if (!slotOptions.value.includes(draft.slot)) draft.slot = slotOptions.value[0] ?? ''
}

async function selectList(listId: number) {
  activeListId.value = listId
  scheduleResults.value = []
  pendingRequests.value = []
  try {
    await loadStatus(listId)
  } catch (error) {
    setError(error, '演练占用清单状态读取失败')
  }
}

function syncPlanCoverage() {
  const plan = confirmedPlans.value.find((item) => Number(item.id) === createForm.planId)
  const coverage = coverageOf(plan)
  createForm.subjects = coverage.subjects
  createForm.selected = [...coverage.subjects]
  createForm.mines = mineOptions.value.filter((mine) => coverage.mineIds.includes(mine.id))
  createForm.selectedMines = createForm.mines.map((mine) => mine.id)
}

function openCreate() {
  const plan = confirmedPlans.value[0]
  createForm.planId = plan ? Number(plan.id) : 0
  errorMessage.value = ''
  showCreate.value = true
  syncPlanCoverage()
}

async function submitCreate() {
  errorMessage.value = ''
  try {
    const result = await createOccupancyList({
      emergency_plan_id: createForm.planId,
      subjects: createForm.selected,
      mine_ids: createForm.selectedMines,
    })
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    notice.value = result.message
    await reloadAll()
    if (result.entry) await selectList(result.entry.id)
  } catch (error) {
    setError(error, '新增演练占用清单失败')
  }
}

async function confirmList() {
  if (!activeListId.value) return
  errorMessage.value = ''
  try {
    const result = await confirmOccupancyList(activeListId.value)
    if (!result.ok) throw new Error(result.message)
    notice.value = result.message
    await loadStatus(activeListId.value)
  } catch (error) {
    setError(error, '批量确认失败')
  }
}

function addRequest() {
  if (!draft.mine_id || !draft.subject || !draft.slot) return
  pendingRequests.value.push({ mine_id: draft.mine_id, subject: draft.subject, slot: draft.slot })
}

async function submitSchedule() {
  if (!activeListId.value) return
  errorMessage.value = ''
  try {
    const result = await scheduleOccupancy(activeListId.value, pendingRequests.value)
    const detail = (result.detail ?? {}) as { results?: Record<string, unknown>[] }
    scheduleResults.value = (detail.results ?? []).map((item) => ({
      mineName: String(item.mine_name ?? ''),
      subject: String(item.subject ?? ''),
      ok: Boolean(item.ok),
      message: String(item.message ?? ''),
    }))
    notice.value = result.message
    pendingRequests.value = []
    await loadStatus(activeListId.value)
  } catch (error) {
    setError(error, '批排场次失败')
  }
}

async function resume() {
  if (!activeListId.value) return
  errorMessage.value = ''
  try {
    const result = await resumeOccupancy(activeListId.value)
    notice.value = result.message
    await loadStatus(activeListId.value)
  } catch (error) {
    setError(error, '续排场次失败')
  }
}

async function startSession(sessionId: number) {
  if (!activeListId.value) return
  errorMessage.value = ''
  try {
    const result = await startSessionApi(sessionId)
    if (!result.ok) throw new Error(result.message)
    notice.value = result.message
    await loadStatus(activeListId.value)
  } catch (error) {
    setError(error, '开演场次失败')
  }
}

async function joinSessionAction(session: OccupancySession) {
  if (!activeListId.value) return
  errorMessage.value = ''
  try {
    const alreadyClaimed = new Set(
      (status.value?.receipts ?? [])
        .filter((receipt) => receipt.session_id === session.id && receipt.status !== '已释放')
        .map((receipt) => receipt.mine_id),
    )
    const mineId = session.mine_ids.find((id) => !alreadyClaimed.has(id))
    if (mineId === undefined) throw new Error('该场次所有矿山都已领取')
    const result = await joinSession(session.id, mineId)
    notice.value = result.message
    await loadStatus(activeListId.value)
  } catch (error) {
    setError(error, '加入共用场次失败')
  }
}

function openConsume(session: OccupancySession) {
  consumeTarget.value = session
  consumeForm.mineId = session.mine_ids[0] ?? 0
  consumeForm.present = ''
  consumeForm.absent = ''
  consumeForm.score = ''
}

function splitNames(value: string): string[] {
  return value.split(/[、,，\s]+/).map((item) => item.trim()).filter(Boolean)
}

async function submitConsume() {
  if (!consumeTarget.value || !activeListId.value) return
  errorMessage.value = ''
  try {
    const result = await consumeSessionApi({
      session_id: consumeTarget.value.id,
      mine_id: consumeForm.mineId,
      present: splitNames(consumeForm.present),
      absent: splitNames(consumeForm.absent),
      score: consumeForm.score,
    })
    if (!result.ok) throw new Error(result.message)
    notice.value = result.message
    consumeTarget.value = null
    await loadStatus(activeListId.value)
  } catch (error) {
    setError(error, '演练记录核销失败')
  }
}

async function arrange(todo: TrainingTodo) {
  errorMessage.value = ''
  try {
    const result = await arrangeTraining(
      todo.id,
      todoDrafts[todo.id] ?? '',
      todoDates[todo.id] ?? '',
      todo.mine_id,
      todo.subject,
    )
    if (!result.ok) throw new Error(result.message)
    notice.value = result.message
    if (activeListId.value) await loadStatus(activeListId.value)
  } catch (error) {
    setError(error, '补训安排失败')
  }
}

async function onConfirmRoster(rosterId: number) {
  try {
    const result = await confirmRoster(rosterId)
    if (!result.ok) throw new Error(result.message)
    notice.value = result.message
    await reloadAll()
  } catch (error) {
    setError(error, '参演名册确认失败')
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.occ-layout { display: flex; gap: 16px; align-items: flex-start; }
.occ-side { width: 240px; flex-shrink: 0; }
.occ-side h3, .occ-main h3 { font-size: 14px; margin: 16px 0 8px; }
.occ-list-item { display: flex; flex-direction: column; gap: 2px; width: 100%; text-align: left; border: 1px solid var(--border); background: #fff; border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; cursor: pointer; }
.occ-list-item.active { border-color: var(--brand); box-shadow: 0 0 0 1px var(--brand) inset; }
.occ-list-item span, .occ-list-item small, .occ-roster small { color: var(--muted); font-size: 12px; }
.occ-roster { display: flex; flex-direction: column; gap: 2px; border-bottom: 1px solid #f0f2f5; padding: 6px 0; font-size: 13px; }
.occ-main { flex: 1; min-width: 0; }
.occ-toolbar { margin-bottom: 8px; }
.occ-notice { color: #067647; font-size: 13px; }
.occ-schedule { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap; margin-bottom: 10px; }
.occ-schedule label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.occ-schedule select { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; }
.occ-results { list-style: none; padding: 0; margin: 8px 0; font-size: 13px; }
.occ-results li { display: flex; gap: 10px; padding: 4px 0; border-bottom: 1px dashed #e5e7eb; }
.occ-checks { display: flex; flex-wrap: wrap; gap: 12px; }
.occ-checks label { display: inline-flex; align-items: center; gap: 4px; font-size: 13px; }
.occ-chip { display: inline-block; background: #f1f5f9; border-radius: 12px; padding: 2px 8px; margin: 2px 4px 2px 0; font-size: 12px; }
.ok-text { color: #067647; }
</style>
