type IconName = 'workspace' | 'runs' | 'experiments' | 'settings' | 'arrow' | 'play' | 'check' | 'download' | 'chevron' | 'code' | 'file' | 'shield' | 'clock' | 'close' | 'terminal' | 'menu' | 'compare' | 'globe' | 'alert';
const paths: Record<IconName, string> = {
  workspace: 'M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v6H3zM14 15h7v6h-7z',
  runs: 'M8 4h13M8 12h13M8 20h13M3 4h.01M3 12h.01M3 20h.01',
  experiments: 'M9 3h6M10 3v6L4 19a1.3 1.3 0 001 2h14a1.3 1.3 0 001-2L14 9V3M8 15h8',
  settings: 'M12 8a4 4 0 100 8 4 4 0 000-8M9 3h6l1 3 3 1 2 5-2 5-3 1-1 3H9l-1-3-3-1-2-5 2-5 3-1z',
  arrow: 'M4 12h16M14 6l6 6-6 6', play: 'M7 4l14 8-14 8z', check: 'M5 12l4 4L19 6',
  download: 'M12 3v12M7 10l5 5 5-5M4 16v5h16v-5', chevron: 'M9 5l7 7-7 7',
  code: 'M8 5l-6 7 6 7M16 5l6 7-6 7M14 3l-4 18', file: 'M14 2H5v20h14V7l-5-5zM14 2v6h5M8 12h8M8 16h8',
  shield: 'M12 2l9 4v6c0 5-9 10-9 10S3 17 3 12V6l9-4zM8 12l3 3 5-6', clock: 'M12 8v5l3 2M22 12a10 10 0 11-20 0 10 10 0 0120 0',
  close: 'M5 5l14 14M5 19L19 5', terminal: 'M4 7l5 5-5 5M12 17h8', menu: 'M3 5h18M3 12h18M3 19h18',
  compare: 'M4 5h6v14H4zM14 5h6v14h-6z', globe: 'M22 12a10 10 0 11-20 0 10 10 0 0120 0M2 12h20M12 2c-6 5-6 15 0 20 6-5 6-15 0-20',
  alert: 'M12 3L2 21h20L12 3zM12 9v5M12 17h.01',
};
export function Icon({name, size = 18}: {name: IconName; size?: number}) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>;
}
export function Brand({small = false}: {small?: boolean}) {
  return <div className="brand"><svg width="36" height="36" viewBox="0 0 40 40" fill="none" aria-hidden="true"><rect width="40" height="40" rx="10" fill="var(--accent-muted)"/><path d="M10 28V13l10 9 10-9v15M20 22v8" stroke="var(--accent)" strokeWidth="2.5" strokeLinejoin="round"/></svg>{!small && <span>MIZAN<span className="brand-lab">LAB</span></span>}</div>;
}
