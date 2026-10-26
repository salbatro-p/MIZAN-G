import { useEffect, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { api, downloadJson } from './api';
import { ar, en } from './locales';
import type { CopyKey } from './locales';
import { Brand, Icon } from './icons';
import { checkStatus, defaults, duration, elapsedSeconds, isActive, providerReady, sandboxReady, showValue, validateConfig } from './types';
import type { Fixture, Health, Run, RunConfig, RunEvent } from './types';

type Page = 'workspace' | 'runs' | 'experiments' | 'settings';
type Translate = (key: CopyKey | string) => string;
const safeGet = (key: string) => { try { return localStorage.getItem(`mizan.${key}`); } catch { return null; } };
const saveLocal = (key: string, value: string) => { try { localStorage.setItem(`mizan.${key}`, value); } catch { /* Restricted browser storage does not block runs. */ } };
const readConfig = (): RunConfig | null => { try { return validateConfig(JSON.parse(safeGet('config') || 'null')); } catch { return null; } };
const shortId = (id: string) => id.slice(0, 8);
const listOf = (value: unknown): unknown[] => Array.isArray(value) ? value : value ? [value] : [];

function Status({value, t}: {value: string; t: Translate}) {
  return <span className={`status status-${value}`}><i />{t(value)}</span>;
}
function Mode({run, t}: {run: Run; t: Translate}) {
  return <span className={`mode ${(run.mode || run.config.provider).toLowerCase().includes('sim') ? 'sim' : 'real'}`}>{(run.mode || run.config.provider).toLowerCase().includes('sim') ? t('simulation') : t('real')}</span>;
}
function Empty({title, children, icon = 'terminal'}: {title: string; children?: ReactNode; icon?: 'terminal' | 'experiments' | 'file'}) {
  return <div className="empty"><div className="empty-icon"><Icon name={icon} size={26}/></div><h3>{title}</h3>{children && <p>{children}</p>}</div>;
}
function Field({label, children, hint}: {label: string; children: ReactNode; hint?: string}) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}
function DetailValue({value}: {value: unknown}) {
  if (value === null || value === undefined) return <span className="muted">—</span>;
  if (typeof value !== 'object') return <p className="detail-value">{String(value)}</p>;
  return <pre className="json-code" dir="ltr">{showValue(value)}</pre>;
}

export default function App() {
  const [language, setLanguage] = useState(safeGet('language') === 'ar' ? 'ar' : 'en');
  const [theme, setTheme] = useState(safeGet('theme') === 'light' ? 'light' : 'dark');
  const [page, setPage] = useState<Page>(() => { const saved = safeGet('page'); return ['workspace', 'runs', 'experiments', 'settings'].includes(saved ?? '') ? saved as Page : 'workspace'; });
  const [collapsed, setCollapsed] = useState(false);
  const [health, setHealth] = useState<Health | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [fixtures, setFixtures] = useState<Fixture[]>([]);
  const [config, setConfig] = useState<RunConfig>(readConfig() || defaults);
  const [draftConfig, setDraftConfig] = useState<RunConfig>(config);
  const [fixtureId, setFixtureId] = useState('');
  const [repo, setRepo] = useState('');
  const [issue, setIssue] = useState('');
  const [selectedId, setSelectedId] = useState(safeGet('selected') || '');
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [connectionError, setConnectionError] = useState('');
  const [eventError, setEventError] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [probing, setProbing] = useState(false);
  const [probingSandbox, setProbingSandbox] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [comparison, setComparison] = useState<string[]>([]);
  const [compareOpen, setCompareOpen] = useState(false);
  const [experimentNotice, setExperimentNotice] = useState('');
  const initialized = useRef(false);
  const refreshController = useRef<AbortController | null>(null);
  const importInput = useRef<HTMLInputElement>(null);
  const pendingStart = useRef<{fingerprint: string; requestId: string} | null>(null);
  const pendingRetry = useRef<{runId: string; requestId: string} | null>(null);
  const t: Translate = key => (language === 'ar' ? ar : en)[key as CopyKey] ?? key.replaceAll('_', ' ');
  const current = runs.find(run => run.id === selectedId);
  const modelReady = providerReady(config, health);
  const dockerReady = sandboxReady(config, health);

  useEffect(() => { document.documentElement.lang = language; document.documentElement.dir = language === 'ar' ? 'rtl' : 'ltr'; saveLocal('language', language); }, [language]);
  useEffect(() => { document.documentElement.dataset.theme = theme; saveLocal('theme', theme); }, [theme]);
  useEffect(() => { saveLocal('page', page); setError(''); setNotice(''); }, [page]);
  useEffect(() => { saveLocal('selected', selectedId); }, [selectedId]);

  const refresh = async (restart = false) => {
    if (refreshController.current && !restart) return;
    refreshController.current?.abort();
    const controller = new AbortController();
    refreshController.current = controller;
    const options = {signal: controller.signal};
    try {
      const [newHealth, newRuns, newFixtures, serverConfig] = await Promise.all([
        api<Health>('/health', options), api<Run[]>('/runs', options),
        api<Fixture[]>('/fixtures', options), api<RunConfig>('/config', options),
      ]);
      if (controller.signal.aborted || refreshController.current !== controller) return;
      setHealth(newHealth); setRuns(newRuns); setFixtures(newFixtures); setConnectionError('');
      if (!initialized.current) {
        initialized.current = true;
        if (!readConfig()) { const initial = validateConfig(serverConfig); setConfig(initial); setDraftConfig(initial); }
        if (newFixtures[0]) { setFixtureId(newFixtures[0].id); setRepo(newFixtures[0].path); setIssue(newFixtures[0].issue); }
      }
    } catch (err) {
      if (!controller.signal.aborted && refreshController.current === controller) setConnectionError(err instanceof Error ? err.message : String(err));
    } finally {
      controller.abort();
      if (refreshController.current === controller) { setLoading(false); refreshController.current = null; }
    }
  };
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2500);
    return () => { window.clearInterval(timer); refreshController.current?.abort(); refreshController.current = null; };
  }, []);
  useEffect(() => {
    setEvents([]); setEventError('');
    if (!selectedId) return;
    let active = true; let controller: AbortController | null = null;
    const update = async () => {
      if (controller) return;
      controller = new AbortController();
      try { const result = await api<RunEvent[]>(`/runs/${encodeURIComponent(selectedId)}/events?after=0`, {signal: controller.signal}); if (active) { setEvents(result); setEventError(''); } }
      catch (err) { if (active) setEventError(err instanceof Error ? err.message : String(err)); }
      finally { controller = null; }
    };
    void update(); const timer = window.setInterval(() => void update(), 1500);
    return () => { active = false; window.clearInterval(timer); controller?.abort(); };
  }, [selectedId]);
  useEffect(() => {
    if (page !== 'experiments') return;
    const controller = new AbortController();
    api<{runs: Run[]; notice: string}>('/experiments', {signal: controller.signal})
      .then(result => { if (!controller.signal.aborted) setExperimentNotice(result.notice); })
      .catch(() => { if (!controller.signal.aborted) setExperimentNotice(''); });
    return () => controller.abort();
  }, [page]);

  function openRun(run: Run) { setSelectedId(run.id); setPage('workspace'); }
  async function openSavedRun(id: string) {
    setError('');
    try {
      const record = runs.find(run => run.id === id) ?? await api<Run>(`/runs/${encodeURIComponent(id)}`);
      setRuns(previous => previous.some(run => run.id === id) ? previous : [...previous, record]);
      openRun(record);
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
  }
  function newRun() { setSelectedId(''); setPage('workspace'); setError(''); }
  function chooseFixture(id: string) {
    setFixtureId(id); const fixture = fixtures.find(item => item.id === id);
    if (fixture) { setRepo(fixture.path); setIssue(fixture.issue); }
  }
  async function probeModel() {
    setProbing(true); setError(''); setNotice('');
    try {
      const result = await api<Health['real_provider']>('/provider/probe', {method: 'POST', body: JSON.stringify({...validateConfig(draftConfig), provider: 'real'})});
      if (result.available) setNotice(result.message); else setError(result.message);
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
    finally { setProbing(false); }
  }
  async function startRun(event: FormEvent) {
    event.preventDefault(); setError(''); setStarting(true);
    try {
      const validated = validateConfig(config);
      const fingerprint = JSON.stringify({repo, issue, config: validated});
      if (pendingStart.current?.fingerprint !== fingerprint) pendingStart.current = {fingerprint, requestId: crypto.randomUUID()};
      const record = await api<Run>('/runs', {method: 'POST', body: JSON.stringify({repo, issue, config: validated, request_id: pendingStart.current.requestId})});
      pendingStart.current = null;
      setRuns(previous => [record, ...previous.filter(run => run.id !== record.id)]); setSelectedId(record.id);
    } catch (err) { setError(err instanceof Error ? t(err.message) : String(err)); }
    finally { setStarting(false); }
  }
  async function probeSandbox() {
    setProbingSandbox(true); setError(''); setNotice('');
    try {
      const result = await api<Health['sandbox']>('/sandbox/probe', {method: 'POST', body: JSON.stringify(validateConfig(draftConfig))});
      if (result.available) setNotice(result.message); else setError(result.message);
      await refresh();
    } catch (err) { setError(err instanceof Error ? t(err.message) : String(err)); }
    finally { setProbingSandbox(false); }
  }
  async function retryRun() {
    if (!current || retrying || isActive(current)) return;
    setRetrying(true); setError('');
    try {
      if (pendingRetry.current?.runId !== current.id) pendingRetry.current = {runId: current.id, requestId: crypto.randomUUID()};
      const record = await api<Run>(`/runs/${encodeURIComponent(current.id)}/retry`, {method: 'POST', body: JSON.stringify({request_id: pendingRetry.current.requestId})});
      pendingRetry.current = null;
      setRuns(previous => [record, ...previous.filter(run => run.id !== record.id)]); openRun(record);
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
    finally { setRetrying(false); }
  }
  async function cancelRun() {
    if (!current || cancelling) return; setCancelling(true); setError('');
    try { const record = await api<Run>(`/runs/${encodeURIComponent(current.id)}/cancel`, {method: 'POST'}); setRuns(previous => previous.map(run => run.id === record.id ? record : run)); }
    catch (err) { setError(err instanceof Error ? err.message : String(err)); }
    finally { setCancelling(false); }
  }
  function toggleCompare(id: string) { setComparison(previous => previous.includes(id) ? previous.filter(item => item !== id) : previous.length < 2 ? [...previous, id] : [previous[1], id]); }
  function saveSettings(event: FormEvent) {
    event.preventDefault(); setError(''); setNotice('');
    try { const validated = validateConfig(draftConfig); setConfig(validated); saveLocal('config', JSON.stringify(validated)); setNotice(t('saved')); }
    catch (err) { setError(t(err instanceof Error ? err.message : 'invalidConfig')); }
  }
  async function importConfig(file?: File) {
    if (!file) return; setError(''); setNotice('');
    try { setDraftConfig(validateConfig(JSON.parse(await file.text()))); setNotice(t('importSuccess')); }
    catch (err) { setError(t(err instanceof Error ? err.message : 'invalidConfig')); }
  }

  return <div className={`app-shell ${collapsed ? 'nav-collapsed' : ''}`}>
    <a className="skip-link" href="#main">{t('workspace')}</a>
    <aside className="sidebar">
      <div className="brand-row"><Brand small={collapsed}/><button className="icon-button collapse-button" onClick={() => setCollapsed(!collapsed)} aria-label={t(collapsed ? 'expand' : 'collapse')}><Icon name="menu" size={16}/></button></div>
      <div className="sidebar-caption">{!collapsed && t('local')}</div>
      <nav aria-label={t('workspace')}>{(['workspace', 'runs', 'experiments', 'settings'] as Page[]).map(item => <button key={item} className={`nav-item ${page === item ? 'active' : ''}`} onClick={() => setPage(item)} title={t(item)}><Icon name={item}/><span>{t(item)}</span>{item === 'runs' && runs.length > 0 && <b>{runs.length}</b>}</button>)}</nav>
      {!collapsed && <div className="sidebar-note"><div className="small-label">MIZAN CORE + LAB</div><p>{t('tagline')}</p><div className="local-dot"><i />{t('localOnly')}</div></div>}
      <div className="sidebar-bottom"><button className="language-button" onClick={() => setLanguage(language === 'en' ? 'ar' : 'en')} title={t('language')}><Icon name="globe"/><span>{language === 'en' ? 'العربية' : 'English'}</span></button>{!collapsed && <span className="version">v{health?.version ?? '0.1.0'}</span>}</div>
    </aside>
    <div className="workbench">
      <header className="topbar"><div className="breadcrumb"><span>MIZAN Lab</span><Icon name="chevron" size={13}/><strong>{t(page)}</strong>{current && page === 'workspace' && <><Icon name="chevron" size={13}/><code>{shortId(current.id)}</code></>}</div><div className="topbar-end"><span className={`connection ${connectionError ? 'offline' : ''}`}><i />{t(loading ? 'connecting' : connectionError ? 'disconnected' : 'connected')}</span><button className="button small" onClick={newRun}><span>＋</span>{t('newRun')}</button></div></header>
      <div className={`content-grid ${page === 'settings' || page === 'experiments' ? 'full-width' : ''}`}>
        <main id="main" className="main-panel">
          {connectionError && <div className="banner warning" role="status"><Icon name="alert"/><div>{t('reconnectNotice')}<small>{t(connectionError)}</small></div><button onClick={() => void refresh(true)}>{t('refresh')}</button></div>}
          {error && <div className="banner danger" role="alert"><Icon name="alert"/><span>{t(error)}</span><button className="icon-button" aria-label={t('close')} onClick={() => setError('')}><Icon name="close"/></button></div>}
          {notice && <div className="banner success" role="status"><Icon name="check"/>{notice}</div>}
          {loading ? <div className="loading" role="status"><span className="spinner"/>{t('loading')}</div> : <>
            {page === 'workspace' && (current ? <RunDetail run={current} events={events} eventError={eventError} t={t} onBack={newRun} cancel={cancelRun} cancelling={cancelling} retry={retryRun} retrying={retrying} openParent={id => void openSavedRun(id)}/> : <>
              <div className="page-heading hero"><div className="eyebrow"><span className="tiny-square"/>{t('workspace')} / 01</div><h1>{t('heading')}</h1><p>{t('intro')}</p></div>
              <form onSubmit={startRun} className="composer panel">
                <div className="panel-heading"><div><Icon name="terminal"/><h2>{t('newRun')}</h2></div><span className="small-label">PYTHON</span></div>
                <div className="form-body"><div className="section-label"><span>01</span>{t('repo')}</div>
                  <Field label={t('project')} hint={t('fixtureHint')}><select value={fixtureId} onChange={event => chooseFixture(event.target.value)} required><option value="" disabled>{t('project')}</option>{fixtures.map(fixture => <option key={fixture.id} value={fixture.id}>{fixture.name}</option>)}</select></Field>
                  {config.runner === 'docker' && <Field label={t('customRepo')}><input dir="ltr" value={repo} onChange={event => setRepo(event.target.value)} required/></Field>}
                  <div className="repository-path" dir="ltr"><Icon name="file" size={14}/>{repo || '—'}</div>
                  <div className="section-label"><span>02</span>{t('issue')}</div>
                  <Field label={t('issue')} hint={t('issueHint')}><textarea value={issue} onChange={event => setIssue(event.target.value)} rows={5} placeholder={t('issuePlaceholder')} required/></Field>
                  <div className="section-label"><span>03</span>{t('configuration')}<button type="button" className="text-button" onClick={() => { setDraftConfig(config); setPage('settings'); }}>{t('viewConfig')}<Icon name="arrow" size={13}/></button></div>
                  <div className="config-grid"><Field label={t('policy')}><select value={config.policy} onChange={event => setConfig({...config, policy: event.target.value as RunConfig['policy']})}>{(['off', 'always', 'selective'] as const).map(policy => <option key={policy} value={policy}>{t(policy)}</option>)}</select></Field><Field label={`${t('budget')} · s`}><input type="number" min="1" value={config.total_seconds} onChange={event => setConfig({...config, total_seconds: Number(event.target.value)})} required/></Field></div>
                  <div className="configuration-line"><span>{t('profile')}: <strong>{t('settingsProfile')}</strong></span><span>{config.max_candidates} {t('candidates')}<i/> {config.max_tool_calls} {t('toolCalls')}</span></div>
                  <div className={`provider-note ${config.provider === 'simulation' ? 'simulation-note' : ''}`}><Icon name="shield"/><div><strong>{t(config.provider === 'simulation' ? 'simulation' : 'real')}</strong><p>{config.provider === 'simulation' ? t('simulationNote') : modelReady ? health!.real_provider.message : t('realUnavailable')}</p></div></div>
                </div>
                <div className="composer-footer"><span><Icon name="shield" size={14}/>{t('startHint')}</span><button className="button primary" type="submit" disabled={starting || !repo || !issue.trim() || !!connectionError || (config.provider === 'real' && !modelReady) || (config.runner === 'docker' && !dockerReady)}><Icon name="play" size={15}/>{t(starting ? 'starting' : 'start')}</button></div>
              </form>
              <section className="recent-section"><div className="section-heading"><h2>{t('recent')}</h2><button className="text-button" onClick={() => setPage('runs')}>{t('allRuns')}<Icon name="arrow" size={15}/></button></div>{runs.length ? <div className="recent-list">{runs.slice(0, 3).map(run => <button className="recent-run" key={run.id} onClick={() => openRun(run)}><div className="run-glyph"><Icon name="code"/></div><div className="recent-run-title"><strong>{run.issue}</strong><span><code>{shortId(run.id)}</code> · {t(run.config.policy)} · {duration(run) === null ? '—' : `${duration(run)!.toFixed(1)}s`}</span></div><Status value={run.status} t={t}/><Icon name="chevron" size={16}/></button>)}</div> : <Empty title={t('noRuns')}>{t('noRunsBody')}</Empty>}</section>
            </>)}
            {page === 'runs' && <><div className="page-heading"><div className="eyebrow">{t('runs')} / 02</div><h1>{t('runHistory')}</h1><p>{t('runHistoryIntro')}</p></div><div className="section-heading"><span className="muted">{comparison.length}/2 {t('selected')}</span><button className="button" disabled={comparison.length !== 2} onClick={() => setCompareOpen(true)}><Icon name="compare"/>{t('compare')}</button></div><RunTable runs={runs} t={t} openRun={openRun} comparison={comparison} toggleCompare={toggleCompare}/></>}
            {page === 'experiments' && <Experiments runs={runs} t={t} notice={experimentNotice} openRun={openRun} comparison={comparison} toggleCompare={toggleCompare} onCompare={() => setCompareOpen(true)}/>}
            {page === 'settings' && <><div className="page-heading"><div className="eyebrow">{t('settings')} / 04</div><h1>{t('settingsTitle')}</h1><p>{t('settingsIntro')}</p></div><form className="settings-form" onSubmit={saveSettings}>
              <section className="panel settings-section"><div className="panel-heading"><div><Icon name="settings"/><h2>{t('inferenceSettings')}</h2></div></div><div className="form-body"><div className="config-grid"><Field label={t('provider')}><select value={draftConfig.provider} onChange={event => setDraftConfig({...draftConfig, provider: event.target.value as RunConfig['provider']})}><option value="simulation">{t('simulation')}</option><option value="real">{t('real')}</option></select></Field><Field label={t('runner')}><select value={draftConfig.runner} onChange={event => setDraftConfig({...draftConfig, runner: event.target.value as RunConfig['runner']})}><option value="trusted_fixture">{t('trusted_fixture')}</option><option value="docker">{t('docker')}</option></select></Field></div>{draftConfig.runner === 'docker' && <Field label={t('dockerImage')} hint={t('dockerImageHint')}><input value={draftConfig.docker_image} dir="ltr" onChange={event => setDraftConfig({...draftConfig, docker_image: event.target.value})} placeholder="python@sha256:…" required/></Field>}<Field label={t('modelId')}><input value={draftConfig.model} dir="ltr" onChange={event => setDraftConfig({...draftConfig, model: event.target.value})} placeholder={t('modelPlaceholder')}/></Field><Field label={t('endpoint')} hint={t('endpointHint')}><input value={draftConfig.endpoint} dir="ltr" onChange={event => setDraftConfig({...draftConfig, endpoint: event.target.value})} placeholder="http://127.0.0.1:8001/v1"/></Field><Field label={t('policy')}><select value={draftConfig.policy} onChange={event => setDraftConfig({...draftConfig, policy: event.target.value as RunConfig['policy']})}>{['off', 'always', 'selective'].map(policy => <option key={policy} value={policy}>{t(policy)}</option>)}</select></Field></div></section>
              <section className="panel settings-section"><div className="panel-heading"><div><Icon name="clock"/><h2>{t('budgetsSettings')}</h2></div></div><div className="form-body config-grid">{([['total_seconds', 'totalTime'], ['tool_timeout_seconds', 'toolTimeout'], ['max_tool_calls', 'maxCalls'], ['max_candidates', 'maxCandidates'], ['max_output_bytes', 'maxOutput']] as const).map(([key, label]) => <Field key={key} label={t(label)}><input type="number" min="1" required value={draftConfig[key]} onChange={event => setDraftConfig({...draftConfig, [key]: Number(event.target.value)})}/></Field>)}</div></section>
              <section className="panel settings-section"><div className="panel-heading"><div><Icon name="globe"/><h2>{t('displaySettings')}</h2></div></div><div className="form-body config-grid"><Field label={t('language')}><select value={language} onChange={event => setLanguage(event.target.value)}><option value="en">English</option><option value="ar">العربية</option></select></Field><Field label={t('theme')}><select value={theme} onChange={event => setTheme(event.target.value)}><option value="dark">{t('dark')}</option><option value="light">{t('light')}</option></select></Field></div></section>
              <div className="settings-actions">{draftConfig.runner === 'docker' && <button type="button" className="button" disabled={probingSandbox} onClick={() => void probeSandbox()}><Icon name="shield"/>{t(probingSandbox ? 'connecting' : 'probeSandbox')}</button>}<button type="button" className="button" disabled={probing} onClick={() => void probeModel()}><Icon name="terminal"/>{t(probing ? 'connecting' : 'probeModel')}</button><button type="button" className="button" onClick={() => importInput.current?.click()}><Icon name="file"/>{t('importConfig')}</button><input ref={importInput} type="file" hidden accept="application/json,.json" onChange={event => { void importConfig(event.target.files?.[0]); event.target.value = ''; }}/><button type="button" className="button" onClick={() => { try { downloadJson('mizan-config.json', validateConfig(draftConfig)); } catch { setError(t('invalidConfig')); } }}><Icon name="download"/>{t('exportConfig')}</button><button type="submit" className="button primary"><Icon name="check"/>{t('save')}</button></div>
            </form></>}
          </>}
        </main>
        {page !== 'settings' && page !== 'experiments' && <EvidencePanel run={current && page === 'workspace' ? current : undefined} health={health} config={config} connected={!connectionError && !loading} t={t}/>}
      </div>
      <footer className="footer"><span>MIZAN · {t('tagline')}</span><span><i/>{t('localOnly')}</span></footer>
    </div>
    {compareOpen && <CompareDialog runs={comparison.map(id => runs.find(run => run.id === id)).filter((run): run is Run => !!run)} t={t} close={() => setCompareOpen(false)}/>}
  </div>;
}

function EvidencePanel({run, health, config, connected, t}: {run?: Run; health: Health | null; config: RunConfig; connected: boolean; t: Translate}) {
  const modelReady = providerReady(config, health);
  const dockerReady = sandboxReady(config, health);
  return <aside className="evidence-panel"><div className="evidence-title"><Icon name="shield"/><h2>{t('evidence')}</h2><span className="small-label">LIVE</span></div>{run ? <><div className="evidence-summary"><div className="small-label">{t('selectedCandidate')}</div><strong className="candidate-name" dir="ltr">{showValue(run.summary?.selected_candidate ?? t('none'))}</strong><Status value={run.status} t={t}/></div><div className="evidence-section"><h3>{t('requirements')}</h3>{listOf(run.summary?.requirements).length ? listOf(run.summary?.requirements).map((item, index) => <div className="requirement" key={index}><span className="requirement-index">{String(index + 1).padStart(2, '0')}</span><DetailValue value={item}/></div>) : <p className="muted">{t('noEvidence')}</p>}</div>{listOf(run.summary?.limitations).length > 0 && <div className="evidence-section"><h3>{t('limitations')}</h3>{listOf(run.summary?.limitations).map((item, index) => <div className="limitation" key={index}><DetailValue value={item}/></div>)}</div>}</> : <div className="evidence-placeholder"><div className="evidence-orbit"><Icon name="shield" size={31}/><i/><b/></div><h3>{t('inspectTitle')}</h3><p>{t('inspectBody')}</p><div className="placeholder-line"/><div className="placeholder-line short"/><div className="placeholder-line"/></div>}
    <div className="system-card"><h3>{t('system')}</h3><div className="system-row"><span>{t('api')}</span><span className={connected ? 'text-accent' : 'muted'}><i className={`state-dot ${connected ? 'good' : ''}`}/>{t(connected ? 'connected' : 'unavailable')}</span></div><div className="system-row"><span>{t('model')}</span><span className={modelReady ? 'text-accent' : 'muted'}><i className={`state-dot ${modelReady ? 'good' : ''}`}/>{t(modelReady ? 'available' : 'unavailable')}</span></div><div className="system-row"><span>{t('sandbox')}</span><span className={dockerReady ? 'text-accent' : 'muted'}><i className={`state-dot ${dockerReady ? 'good' : ''}`}/>{t(dockerReady ? 'available' : 'unavailable')}</span></div><p className="system-message">{modelReady ? health!.real_provider.message : t('modelProbeRequired')}</p>{config.runner === 'docker' && <p className="system-message">{dockerReady ? health!.sandbox.message : t('sandboxProbeRequired')}</p>}</div><div className="boundary-note"><Icon name="shield" size={16}/><div><h3>{t('boundaries')}</h3><p>{t('boundariesText')}</p></div></div>
  </aside>;
}

function RunTable({runs, t, openRun, comparison, toggleCompare}: {runs: Run[]; t: Translate; openRun: (run: Run) => void; comparison: string[]; toggleCompare: (id: string) => void}) {
  if (!runs.length) return <Empty title={t('noRuns')}>{t('noRunsBody')}</Empty>;
  return <div className="table-wrap panel"><table className="runs-table"><thead><tr><th className="check-column"><Icon name="compare" size={16}/></th><th>{t('run')}</th><th>{t('status')}</th><th>{t('policy')}</th><th>{t('duration')}</th><th>{t('mode')}</th><th>{t('actions')}</th></tr></thead><tbody>{runs.map(run => <tr key={run.id}><td><input type="checkbox" aria-label={`${t('compareCheck')} ${shortId(run.id)}`} checked={comparison.includes(run.id)} onChange={() => toggleCompare(run.id)}/></td><td><button className="run-name" onClick={() => openRun(run)}>{run.issue}</button><div className="table-meta"><code>{shortId(run.id)}</code><span>{new Date(run.created_at).toLocaleString()}</span></div></td><td><Status value={run.status} t={t}/></td><td>{t(run.config.policy)}</td><td className="mono">{duration(run) === null ? '—' : `${duration(run)!.toFixed(2)}s`}</td><td><Mode run={run} t={t}/></td><td><button className="icon-button" aria-label={`${t('inspect')} ${shortId(run.id)}`} onClick={() => openRun(run)}><Icon name="arrow"/></button></td></tr>)}</tbody></table></div>;
}

function RunDetail({run, events, eventError, t, onBack, cancel, cancelling, retry, retrying, openParent}: {run: Run; events: RunEvent[]; eventError: string; t: Translate; onBack: () => void; cancel: () => Promise<void>; cancelling: boolean; retry: () => Promise<void>; retrying: boolean; openParent: (id: string) => void}) {
  const [tab, setTab] = useState<'patch' | 'checks' | 'evidence' | 'events' | 'artifacts'>('patch');
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(timer); }, []);
  const elapsed = elapsedSeconds(run, events, now);
  const percentage = elapsed === null ? 0 : Math.min(100, elapsed / run.config.total_seconds * 100);
  const diff = typeof run.summary?.diff === 'string' ? run.summary.diff : '';
  const checks = listOf(run.summary?.checks);
  const latest = events[events.length - 1];
  return <>
    <button className="text-button back-button" onClick={onBack}><span>←</span>{t('back')}</button>
    <div className="page-heading run-heading"><div className="eyebrow">{t('details')} / <code>{shortId(run.id)}</code></div><h1>{run.issue}</h1><div className="run-heading-meta"><Status value={run.status} t={t}/><Mode run={run} t={t}/><span>{t(run.config.policy)}</span><span>{new Date(run.created_at).toLocaleString()}</span></div></div>
    {run.parent_id && <p className="retry-note">{t('retryExplanation')} <button className="text-button" onClick={() => openParent(run.parent_id!)}>{t('parentRun')} <code>{shortId(run.parent_id)}</code></button></p>}
    {run.error && <div className="banner danger" role="alert"><Icon name="alert"/>{run.error}</div>}
    <section className="panel run-progress"><div className="progress-title"><h2>{t('pipeline')}</h2><div className="run-actions">{!isActive(run) && <button className="button small" onClick={() => void retry()} disabled={retrying}><Icon name="play" size={14}/>{t(retrying ? 'starting' : 'retry')}</button>}{isActive(run) && <button className="button small danger-button" onClick={() => void cancel()} disabled={cancelling}><Icon name="close" size={14}/>{t(cancelling ? 'cancelling' : 'cancel')}</button>}<a className="button small" href={`/api/runs/${encodeURIComponent(run.id)}/export`} download><Icon name="download" size={14}/>{t('export')}</a></div></div><div className="metrics-row"><div><span>{t('elapsed')}</span><strong data-testid="elapsed-time">{elapsed === null ? '—' : `${elapsed.toFixed(1)}s`}<small>/ {run.config.total_seconds}s</small></strong></div><div><span>{t('remaining')}</span><strong>{isActive(run) && elapsed !== null ? `${Math.max(0, run.config.total_seconds - elapsed).toFixed(0)}s` : '—'}</strong></div><div><span>{t('toolCalls')}</span><strong>{typeof run.summary?.tool_calls === 'number' ? run.summary.tool_calls : '—'}<small>/ {run.config.max_tool_calls}</small></strong></div></div><div className="budget-track" role="progressbar" aria-label={t('budget')} aria-valuemin={0} aria-valuemax={run.config.total_seconds} aria-valuenow={elapsed === null ? 0 : Math.min(elapsed, run.config.total_seconds)}><span style={{width: `${percentage}%`}}/></div><div className="latest-event"><i className={isActive(run) ? 'pulse' : ''}/><span>{t('stage')}</span><code>{latest ? t(latest.type) : t('pending')}</code>{latest && <time>{new Date(latest.created_at).toLocaleTimeString()}</time>}</div></section>
    <section className="panel detail-panel"><div className="tabs" role="tablist" aria-label={t('details')}>{(['patch', 'checks', 'evidence', 'events', 'artifacts'] as const).map(item => <button id={`tab-${item}`} key={item} role="tab" aria-selected={tab === item} aria-controls={`content-${item}`} onClick={() => setTab(item)} className={tab === item ? 'active' : ''}>{t(item)}{item === 'checks' && checks.length > 0 && <span>{checks.length}</span>}{item === 'events' && events.length > 0 && <span>{events.length}</span>}</button>)}</div><div className="tab-content" role="tabpanel" id={`content-${tab}`} aria-labelledby={`tab-${tab}`}>
      {tab === 'patch' && (diff ? <><div className="code-toolbar"><span><Icon name="code" size={14}/> unified diff</span><a className="text-button" href={`/api/runs/${encodeURIComponent(run.id)}/patch`} download>{t('downloadPatch')}<Icon name="download" size={14}/></a></div><pre className="diff" dir="ltr"><code>{diff.split('\n').map((line, index) => <span key={index} className={line.startsWith('@@') ? 'diff-hunk' : line.startsWith('+') && !line.startsWith('+++') ? 'diff-add' : line.startsWith('-') && !line.startsWith('---') ? 'diff-remove' : line.startsWith('diff ') || line.startsWith('+++') || line.startsWith('---') ? 'diff-header' : ''}><i>{index + 1}</i>{line || ' '}</span>)}</code></pre></> : <Empty title={t('noPatch')} icon="file">{isActive(run) ? t('noEvidence') : t('boundariesText')}</Empty>)}
      {tab === 'checks' && <div className="padded"><div className="inline-note"><Icon name="shield"/>{t('checkCaution')}</div>{checks.length ? checks.map((check, index) => <CheckCard value={check} key={index} index={index} t={t}/>) : <Empty title={t('noChecks')}/>}</div>}
      {tab === 'evidence' && <div className="padded"><h3>{t('candidateDetails')}</h3>{listOf(run.summary?.candidates).length ? listOf(run.summary?.candidates).map((candidate, index) => <details className="candidate-details" key={index} open={index === 0}><summary>{t('candidates')} {index + 1}</summary><DetailValue value={candidate}/></details>) : <p className="muted">{t('noEvidence')}</p>}<h3>{t('requirements')}</h3><DetailValue value={run.summary?.requirements}/><h3>{t('limitations')}</h3><DetailValue value={run.summary?.limitations}/></div>}
      {tab === 'events' && <div className="padded">{eventError && <div className="banner warning">{t('reconnectNotice')}<small>{t(eventError)}</small></div>}{events.length ? <div className="event-list">{events.map(event => <details key={event.seq} className="event-item"><summary><span className="event-seq">{String(event.seq).padStart(2, '0')}</span><span>{t(event.type)}</span><time>{new Date(event.created_at).toLocaleTimeString()}</time><Icon name="chevron" size={14}/></summary><DetailValue value={event.data}/></details>)}</div> : <Empty title={t('noEvents')}/>}</div>}
      {tab === 'artifacts' && <div className="padded"><p className="muted">{t('artifactsIntro')}</p><a className="artifact" href={`/api/runs/${encodeURIComponent(run.id)}/export`} download><Icon name="file" size={24}/><span><strong>{t('record')}</strong><small>{t('recordDescription')}</small></span><Icon name="download"/></a>{diff && <a className="artifact" href={`/api/runs/${encodeURIComponent(run.id)}/patch`} download><Icon name="code" size={24}/><span><strong>patch.diff</strong><small>{t('patchDescription')}</small></span><Icon name="download"/></a>}<button className="artifact" onClick={() => downloadJson(`mizan-${shortId(run.id)}-config.json`, run.config)}><Icon name="settings" size={24}/><span><strong>{t('immutable')}</strong><small>{t('configDescription')}</small></span><Icon name="download"/></button></div>}
    </div></section>
  </>;
}

function CheckCard({value, index, t}: {value: unknown; index: number; t: Translate}) {
  const check = value && typeof value === 'object' ? value as Record<string, unknown> : {name: showValue(value)};
  const status = checkStatus(check);
  return <details className="check-card"><summary><Icon name="terminal"/><strong>{showValue(check.name ?? check.kind ?? check.command ?? `${t('checks')} ${index + 1}`)}</strong><Status value={status} t={t}/><Icon name="chevron" size={14}/></summary><DetailValue value={value}/></details>;
}

function Experiments({runs, t, notice, openRun, comparison, toggleCompare, onCompare}: {runs: Run[]; t: Translate; notice: string; openRun: (run: Run) => void; comparison: string[]; toggleCompare: (id: string) => void; onCompare: () => void}) {
  const groups = new Map<string, Run[]>();
  for (const run of runs) { const key = `${run.mode || run.config.provider}|${run.config.policy}`; groups.set(key, [...groups.get(key) ?? [], run]); }
  return <><div className="page-heading"><div className="eyebrow">{t('experiments')} / 03</div><h1>{t('experimentTitle')}</h1><p>{t('experimentIntro')}</p></div><div className="banner info"><Icon name="shield"/><div>{t('experimentNotice')}{notice && <small>{notice}</small>}</div></div><div className="experiment-metrics"><div className="panel"><span>{t('recordedRuns')}</span><strong>{runs.length}</strong><small>{t('countHint')}</small></div><div className="panel"><span>{t('policies')}</span><strong>{new Set(runs.map(run => run.config.policy)).size}<small>/ 3</small></strong><small>off · always · selective</small></div><div className="panel"><span>{t('finished')}</span><strong>{runs.filter(run => run.status === 'completed').length}</strong><small>{t('countHint')}</small></div></div><div className="section-heading"><h2>{t('comparisons')}</h2><div className="button-group"><a className="button small" href="/api/experiments/export?format=csv" download><Icon name="download" size={14}/>{t('exportCsv')}</a><a className="button small" href="/api/experiments/export?format=json" download>{t('exportJson')}</a></div></div>{!runs.length ? <Empty title={t('experimentsEmpty')} icon="experiments">{t('experimentsEmptyBody')}</Empty> : <><div className="table-wrap panel"><table><thead><tr><th>{t('mode')}</th><th>{t('policy')}</th><th>{t('count')}</th><th>{t('finished')}</th><th>{t('meanDuration')}</th><th>{t('measured')}</th></tr></thead><tbody>{[...groups.entries()].map(([key, records]) => { const values = records.map(duration).filter((value): value is number => value !== null); return <tr key={key}><td><Mode run={records[0]} t={t}/></td><td>{t(records[0].config.policy)}</td><td className="mono">{records.length}</td><td className="mono">{records.filter(run => run.status === 'completed').length}</td><td className="mono">{values.length ? `${(values.reduce((sum, value) => sum + value, 0) / values.length).toFixed(2)}s` : '—'}</td><td className="mono">{values.length}</td></tr>; })}</tbody></table></div><div className="section-heading history-heading"><h2>{t('runHistory')}</h2><button className="button small" disabled={comparison.length !== 2} onClick={onCompare}><Icon name="compare" size={14}/>{t('compare')} ({comparison.length}/2)</button></div><RunTable runs={runs} t={t} openRun={openRun} comparison={comparison} toggleCompare={toggleCompare}/></>}</>;
}

function CompareDialog({runs, t, close}: {runs: Run[]; t: Translate; close: () => void}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialogRef.current?.showModal(); }, []);
  return <dialog className="compare-dialog" ref={dialogRef} onCancel={close}><div className="dialog-heading"><h2>{t('compareTitle')}</h2><button className="icon-button" onClick={close} aria-label={t('close')} autoFocus><Icon name="close"/></button></div><div className="inline-note"><Icon name="alert"/>{t('comparisonWarning')}</div><div className="comparison-columns">{runs.map(run => <section key={run.id}><div className="eyebrow"><code>{shortId(run.id)}</code></div><h3>{run.issue}</h3><Status value={run.status} t={t}/><dl><dt>{t('mode')}</dt><dd><Mode run={run} t={t}/></dd><dt>{t('policy')}</dt><dd>{t(run.config.policy)}</dd><dt>{t('budget')}</dt><dd>{run.config.total_seconds}s</dd><dt>{t('duration')}</dt><dd>{duration(run)?.toFixed(2) ?? '—'}{duration(run) !== null ? 's' : ''}</dd><dt>{t('model')}</dt><dd>{run.config.model || '—'}</dd><dt>{t('toolCalls')}</dt><dd>{showValue(run.summary?.tool_calls ?? '—')}</dd><dt>{t('selectedCandidate')}</dt><dd>{showValue(run.summary?.selected_candidate ?? '—')}</dd></dl><h3>{t('checks')}</h3><DetailValue value={run.summary?.checks}/><a className="button small" href={`/api/runs/${encodeURIComponent(run.id)}/export`} download><Icon name="download" size={14}/>{t('export')}</a></section>)}</div></dialog>;
}
