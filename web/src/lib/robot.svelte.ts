// The robot's latest status, shared by every page and polled by the layout.
import { getStatus, type Status } from './api.ts';

const DEFAULT_MS = 5000;

export const robot = $state<{ status: Status | null; online: boolean }>({
	status: null,
	online: false
});

export async function refresh() {
	try {
		robot.status = await getStatus();
		robot.online = true;
	} catch {
		robot.online = false;
	}
}

// Pages may ask for a faster rate while mounted; the fastest request wins.
const rates = new Set<{ ms: number }>();
let timer: ReturnType<typeof setTimeout> | undefined;
let polling = false;

function schedule() {
	clearTimeout(timer);
	if (!polling) return;
	const ms = Math.min(DEFAULT_MS, ...[...rates].map((r) => r.ms));
	timer = setTimeout(tick, ms);
}

async function tick() {
	await refresh();
	schedule();
}

/** Starts the shared poll (the layout calls this); returns a function that stops it. */
export function startPolling() {
	polling = true;
	tick();
	return () => {
		polling = false;
		clearTimeout(timer);
	};
}

/** Polls at least every `ms` until the returned function is called. Call from onMount. */
export function pollEvery(ms: number) {
	const rate = { ms };
	rates.add(rate);
	schedule();
	return () => {
		rates.delete(rate);
		schedule();
	};
}
