export type RunConfig = {
  provider: 'simulation' | 'real'; policy: 'off' | 'always' | 'selective';
  total_seconds: number; tool_timeout_seconds: number; max_tool_calls: number;
  max_candidates: number; max_output_bytes: number; model: string; endpoint: string;
  runner: 'trusted_fixture' | 'docker'; docker_image: string;
};
export type Health = {
  status: string; version: string; simulation_available: boolean;
  real_provider: {available: boolean; model?: string; endpoint?: string; message: string};
  sandbox: {available: boolean; image?: string; runtime_available?: boolean; runtime_validated?: boolean; message: string};
};
export type Fixture = {id: string; name: string; path: string; issue: string};
export type Run = {
  id: string; status: string; created_at: string; updated_at: string; started_at?: string | null; parent_id?: string | null; issue: string;
  repo: string; config: RunConfig; mode: string; summary: Record<string, unknown> | null; error: string | null;
};
export type RunEvent = {seq: number; type: string; data: Record<string, unknown>; created_at: string};
export const defaults: RunConfig = {
  provider: 'simulation', policy: 'selective', total_seconds: 90, tool_timeout_seconds: 15,
  max_tool_calls: 20, max_candidates: 2, max_output_bytes: 32768, model: '', endpoint: '', runner: 'trusted_fixture', docker_image: '',
};
export const isActive = (run?: Run | null) => !!run && ['queued', 'running', 'cancelling'].includes(run.status);
export const duration = (run: Run) => typeof run.summary?.duration_seconds === 'number' ? run.summary.duration_seconds : null;
export const providerReady = (config: RunConfig, health: Health | null) => !!health?.real_provider.available
  && health.real_provider.model === config.model
  && health.real_provider.endpoint?.replace(/\/+$/, '') === config.endpoint.replace(/\/+$/, '');
export const sandboxReady = (config: RunConfig, health: Health | null) => !!config.docker_image
  && !!health?.sandbox.available && health.sandbox.image === config.docker_image;
export function elapsedSeconds(run: Run, events: RunEvent[], now: number): number | null {
  const recorded = duration(run);
  if (recorded !== null) return recorded;
  if (run.status === 'queued') return 0;
  if (!isActive(run)) return null;
  const startedAt = run.started_at ?? events.find(event => event.type === 'running')?.created_at;
  if (!startedAt) return null;
  const timestamp = Date.parse(startedAt);
  return Number.isFinite(timestamp) ? Math.max(0, (now - timestamp) / 1000) : null;
}
export const showValue = (value: unknown): string => typeof value === 'string' ? value : JSON.stringify(value, null, 2) ?? '—';
export function checkStatus(check: Record<string, unknown>): string {
  if (typeof check.status === 'string' && ['timeout', 'cancelled', 'output_limit', 'cleanup_failed', 'validation_failed'].includes(check.status)) return check.status;
  const classification = typeof check.classification === 'string' ? check.classification : null;
  // A classification is stronger evidence than a subprocess merely finishing.
  if (classification && classification !== 'passed') return classification;
  if (typeof check.status === 'string' && check.status !== 'finished') {
    if (check.status !== 'passed') return check.status;
  }
  // Historical records may lack classification; a nonzero exit can never pass.
  if (typeof check.returncode === 'number' && check.returncode !== 0) return 'execution_error';
  if (classification === 'passed') return 'passed';
  if (check.status === 'finished') return 'inconclusive';
  if (check.status === 'passed' || check.passed === true) return 'passed';
  if (check.passed === false) return 'failed';
  return 'inconclusive';
}

const dockerImagePattern = /^(?:[a-z0-9][a-z0-9._-]*(?::[0-9]+)?\/)*[a-z0-9][a-z0-9._-]*(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?@sha256:[0-9a-f]{64}$/;

function configNumber(value: unknown, integer: boolean): number {
  // Match Pydantic's JSON numeric coercion while rejecting empty/hex strings.
  if (typeof value === 'boolean') return Number(value);
  if (typeof value === 'number') return value;
  if (typeof value === 'string') {
    const text = value.trim();
    if (text.startsWith('_') || text.endsWith('_') || text.includes('__')) throw new Error('invalidConfig');
    if (integer && !/^(?:[+-]?\d(?:_?\d)*|[+-]?\d+\.0+)$/.test(text)) throw new Error('invalidConfig');
    const normalized = text.replaceAll('_', '');
    const pattern = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;
    if (pattern.test(normalized)) return Number(normalized);
  }
  throw new Error('invalidConfig');
}

export function validateConfig(value: unknown): RunConfig {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('invalidConfig');
  const config = {...defaults, ...value} as RunConfig;
  if (!['simulation', 'real'].includes(config.provider) || !['off', 'always', 'selective'].includes(config.policy) || !['trusted_fixture', 'docker'].includes(config.runner)) throw new Error('invalidConfig');
  for (const key of ['total_seconds', 'tool_timeout_seconds', 'max_tool_calls', 'max_candidates', 'max_output_bytes'] as const) {
    const integer = ['max_tool_calls', 'max_candidates', 'max_output_bytes'].includes(key);
    config[key] = configNumber(config[key], integer);
    if (!Number.isFinite(config[key]) || config[key] <= 0) throw new Error('invalidConfig');
    if (integer && !Number.isInteger(config[key])) throw new Error('invalidConfig');
  }
  if (typeof config.model !== 'string' || typeof config.endpoint !== 'string' || typeof config.docker_image !== 'string') throw new Error('invalidConfig');
  if ([...config.model].length > 200 || [...config.endpoint].length > 1000 || [...config.docker_image].length > 300) throw new Error('invalidConfig');
  if (config.endpoint) {
    // WHATWG URL repairs missing authorities that Python's urlsplit rejects.
    if (!/^https?:\/\/[^/?#\\\s]+/i.test(config.endpoint)) throw new Error('invalidEndpoint');
    let endpoint: URL;
    try { endpoint = new URL(config.endpoint); } catch { throw new Error('invalidEndpoint'); }
    if (!['http:', 'https:'].includes(endpoint.protocol) || !endpoint.hostname || endpoint.username || endpoint.password || endpoint.search || endpoint.hash) throw new Error('invalidEndpoint');
    config.endpoint = config.endpoint.replace(/\/+$/, '');
  }
  if (config.docker_image && !dockerImagePattern.test(config.docker_image)) throw new Error('invalidDockerImage');
  if (config.runner === 'docker' && !config.docker_image) throw new Error('invalidDockerImage');
  if (config.total_seconds > 3600 || config.tool_timeout_seconds > 600 || config.max_tool_calls > 200 || config.max_candidates > 10 || config.max_output_bytes < 1024 || config.max_output_bytes > 1048576) throw new Error('invalidConfig');
  if (Object.keys(config).some(key => !Object.hasOwn(defaults, key))) throw new Error('invalidConfig');
  return config;
}
