import type { Experiment, Run, RunInput, Profile, Metric } from './types.ts'
import { compatible } from './domain.ts'

export const experiments: Experiment[] = ['E0-static', 'E0', 'E1', 'E1b']
export const usesModel = (mode: Experiment) => mode === 'E1' || mode === 'E1b'
export function allowed(mode: Experiment, model: Profile, offline: boolean) {
  return (
    usesModel(mode) &&
    compatible(model, offline) &&
    (model.provider_mode === 'byom_api' ||
      (mode === 'E1b' && model.provider_mode === 'local_cli_agent'))
  )
}
export function runInput(
  mode: Experiment,
  offline: boolean,
  id: string,
  profiles: Profile[],
): RunInput | null {
  const result: RunInput = { suite: 'demo-report-app', experiment: mode, strict_offline: offline }
  if (!experiments.includes(mode)) return null
  if (!usesModel(mode)) return result
  const profile = profiles.find((m) => (id ? m.id === id : m.is_default))
  if (!profile || !allowed(mode, profile, offline)) return null
  return id ? { ...result, ai_profile_id: id } : result
}
export const metrics: Record<Metric, string> = {
  checkpoint_coverage: '覆盖率',
  verdict_accuracy: '判定准确率',
  fpr: '误报率 FPR',
  fnr: '漏报率 FNR',
  positive_pass_rate: '正向通过率',
  category_accuracy: '类别准确率',
  location_accuracy: '定位准确率',
  out_of_scope_misjudgments: '范围外误判',
  extra_findings_count: '多余报警',
  duplicate_rate: '重复率',
  ai_schema_pass_rate: 'AI 一次合规率',
}
export const metricKeys = Object.keys(metrics) as Metric[]
export function displayMetric(run: Run, key: Metric, common = false) {
  const source = common ? run.common_metrics : run.metrics
  if (!source) return '暂无数据'
  const part = source.breakdown?.[key] ?? (common ? run.common_breakdown : run.breakdown)?.[key]
  const value = source[key]
  const count = key === 'out_of_scope_misjudgments' || key === 'extra_findings_count'
  const unit = part ? ' · ' + part.numerator + ' / ' + part.denominator : ''
  if (part?.denominator === 0 || value === null) return '不适用' + unit
  if (value === undefined || !Number.isFinite(value)) return '暂无数据'
  return (count ? value + ' 次' : (value * 100).toFixed(2) + '%') + unit
}
export function runScope(run: Run) {
  const s = run.experiment_snapshot_json
  return s.scope ?? s.execution_scope ?? null
}
export function runApplicable(run: Run) {
  const s = run.experiment_snapshot_json
  const list = s.applicable ?? s.applicable_checkpoints
  return Array.isArray(list) ? [...list].sort() : null
}
export function cohort(run: Run) {
  const s = run.experiment_snapshot_json
  if (!run.comparable || !run.metrics) return null
  if (run.experiment !== 'E0-static' && !run.common_metrics) return null
  const scope = runScope(run)
  return JSON.stringify([
    run.suite,
    s.scoring_version ?? null,
    s.rule_version ?? null,
    run.experiment === 'E0-static' ? 'static_only' : (scope ?? 'dynamic'),
  ])
}
export function canCompare(picks: Partial<Record<Experiment, Run>>, run: Run) {
  if (!cohort(run)) return false
  const reference = Object.values(picks)[0]
  if (reference) {
    if (reference.suite !== run.suite) return false
    if (
      (reference.experiment_snapshot_json.scoring_version ?? null) !==
      (run.experiment_snapshot_json.scoring_version ?? null)
    )
      return false
  }
  const ref = picks.E0 ?? picks.E1 ?? picks.E1b
  if (ref && run.experiment !== 'E0-static' && cohort(ref) !== cohort(run)) return false
  return true
}
