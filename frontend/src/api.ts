import type { AppState } from './types';

export interface LoopCommandResponse {
  accepted: boolean;
  message: string;
  loop?: AppState['loop'];
}

export async function fetchState(): Promise<AppState> {
  const response = await fetch('/api/state');
  if (!response.ok) {
    throw new Error(`state request failed: ${response.status}`);
  }
  return response.json();
}

export async function runOnce(): Promise<LoopCommandResponse> {
  const response = await fetch('/api/run-once', { method: 'POST' });
  if (!response.ok) {
    throw new Error(`run-once request failed: ${response.status}`);
  }
  return response.json();
}

export async function startLoop(): Promise<LoopCommandResponse> {
  const response = await fetch('/api/loop/start', { method: 'POST' });
  if (!response.ok) {
    throw new Error(`start-loop request failed: ${response.status}`);
  }
  return response.json();
}

export async function stopLoop(): Promise<LoopCommandResponse> {
  const response = await fetch('/api/loop/stop', { method: 'POST' });
  if (!response.ok) {
    throw new Error(`stop-loop request failed: ${response.status}`);
  }
  return response.json();
}
