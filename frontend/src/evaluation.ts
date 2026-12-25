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
export function cohort(run: Run) {
  const s = run.experiment_snapshot_json
  if (!run.comparable || !run.metrics || !s.dataset_version) return null
  return JSON.stringify([
    run.suite,
    s.dataset_version,
    s.scoring_version,
    s.rule_version,
    s.execution_scope,
    Array.isArray(s.applicable_checkpoints)
      ? [...s.applicable_checkpoints].sort()
      : s.applicable_checkpoints,
  ])
}
