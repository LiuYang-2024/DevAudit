import type { Routes, NodeName, Batch, Preview } from './types.ts'
export const nodes: NodeName[] = ['embedding', 'alignment', 'test_gen', 'cross_verify']
export const emptyRoutes: Routes = {
  embedding: null,
  alignment: null,
  test_gen: null,
  cross_verify: null,
}

export function disclosed(preview: Preview, b?: Batch) {
  const rows = preview.receivers
  if (
    !rows.length ||
    !rows.every(
      (r) =>
        r.host?.trim() &&
        r.model?.trim() &&
        r.ai_profile_id?.trim() &&
        r.nodes?.length &&
        r.nodes.every(
          (n) => nodes.includes(n) && (!b?.routing || b.routing.effective[n] === r.ai_profile_id),
        ),
    )
  )
    return false
  return (
    !b?.routing ||
    b.routing.active_nodes.every(
      (n) =>
        !b.routing!.effective[n] ||
        rows.some((r) => r.nodes?.includes(n) && r.ai_profile_id === b.routing!.effective[n]),
    )
  )
}
