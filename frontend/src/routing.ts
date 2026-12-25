import type { Routes, NodeName, Batch, Preview, Config, Profile, ProfileInput, Routing } from './types.ts'
import { compatible, localModel, supportsCodeRag } from './domain.ts'

export const nodes: NodeName[] = ['embedding', 'alignment', 'test_gen', 'cross_verify']
export const emptyRoutes: Routes = {
  embedding: null,
  alignment: null,
  test_gen: null,
  cross_verify: null,
}

export function routeCompatible(node: NodeName, profile: ProfileInput, offline: boolean) {
  if (!compatible(profile, offline)) return false
  if (node === 'embedding')
    return profile.provider_mode === 'disabled' || profile.provider_mode === 'byom_api'
  return true
}

export interface EmbeddingConflict {
  profileId: string
  label: string
}

export function embeddingConflict(
  config: Pick<Config, 'strict_offline'>,
  routing: Routing | undefined,
  profiles: Profile[],
): EmbeddingConflict | null {
  if (!config.strict_offline) return null
  const id = routing?.routes.embedding
  if (!id) return null
  const profile = profiles.find((m) => m.id === id)
  if (!profile) return { profileId: id, label: id }
  if (profile.provider_mode === 'disabled' || localModel(profile)) return null
  return { profileId: id, label: profile.label || id }
}

export function fallbackEmbeddingRoutes(routing: Routing): Routes {
  return { ...routing.routes, embedding: null }
}

export function crossVerifyConflict(
  config: Pick<Config, 'strict_offline' | 'cross_verify_config'>,
  routing: Routing | undefined,
  profiles: Profile[],
): EmbeddingConflict | null {
  if (!config.strict_offline) return null
  const id = routing?.routes.cross_verify
  if (!id) return null
  const profile = profiles.find((m) => m.id === id)
  if (!profile) return { profileId: id, label: id }
  if (profile.provider_mode === 'disabled' || localModel(profile)) return null
  return { profileId: id, label: profile.label || id }
}

export function fallbackCrossVerifyRoutes(routing: Routing): Routes {
  return { ...routing.routes, cross_verify: null }
}

export function crossVerifyRoutePreview(
  config: Pick<Config, 'ai_provider_mode' | 'ai_profile_id' | 'strict_offline' | 'cross_verify_config'>,
  routing: Routing | undefined,
  profiles: Profile[],
) {
  if (!config.ai_provider_mode || config.ai_provider_mode === 'disabled') {
    return '纯规则模式（交叉验证不可用）'
  }
  const explicitId = routing?.routes.cross_verify
  if (explicitId) {
    const p = profiles.find((m) => m.id === explicitId)
    if (!p) return '显式路由（不可用 · ' + explicitId + '）'
    if (p.provider_mode === 'disabled') return '已显式跳过（' + p.label + ' · disabled）'
    return (p.model_name || p.label) + '（显式路由 · ' + p.label + '）'
  }
  const main = profiles.find((m) => m.id === config.ai_profile_id)
  if (main) return '继承主模型（' + (main.model_name || main.label) + '）'
  return '继承主模型（待选择主模型）'
}

export interface RetrievalPreview {
  modeText: string
  externalNotice: string
}

export function retrievalModePreview(
  config: Pick<Config, 'mode' | 'source_dir' | 'strict_offline' | 'ai_profile_id' | 'retrieval_config'>,
  routing: Routing | undefined,
  profiles: Profile[],
): RetrievalPreview {
  const codeRag = !!config.retrieval_config?.code_rag_enabled && supportsCodeRag(config)
  const graphRag = !!config.retrieval_config?.graph_rag_enabled
  if (!codeRag && !graphRag) {
    return { modeText: '未启用（默认关闭，保持原有审查路径）', externalNotice: '' }
  }
  if (!codeRag && graphRag) {
    return {
      modeText: '仅轻量 GraphRAG（纯本地 SQLite + NetworkX 确定性图谱）',
      externalNotice: '',
    }
  }
  const explicitId = routing?.routes.embedding
  const effId = explicitId !== undefined ? (explicitId ?? routing?.effective.embedding) : null
  const effProfile = effId ? profiles.find((m) => m.id === effId) : undefined
  if (effProfile && effProfile.provider_mode === 'byom_api') {
    if (localModel(effProfile)) {
      return {
        modeText: '本机混合检索（词法/AST + 本机回环 Embedding，无云转发）',
        externalNotice: '',
      }
    }
    if (config.strict_offline) {
      return {
        modeText: '严格离线冲突：embedding 绑定了外部模型，请先回退纯本地词法检索',
        externalNotice: '',
      }
    }
    return {
      modeText: '外部 Embedding 混合检索（' + effProfile.label + '）',
      externalNotice:
        '外发向量化将纳入 D2 单批隐私授权清单，拒绝授权时自动回退纯本地词法检索。',
    }
  }
  return {
    modeText: '纯本地词法/AST 检索（100% 离线可用）',
    externalNotice: '',
  }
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
