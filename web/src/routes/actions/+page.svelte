<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { ApiError, getActions, runAction, type Action } from '#lib/api.ts';
	import { pollEvery, refresh, robot } from '#lib/robot.svelte.ts';
	import MoverState from '#lib/MoverState.svelte';
	import StopButton from '#lib/StopButton.svelte';

	const ICONS: Record<string, string> = {
		stand: '🐢',
		sit: '🪑',
		lie_down: '🛏️',
		wave: '👋',
		shake_hands: '🤝',
		stretch: '🧘',
		wiggle: '〰️',
		dance: '💃',
		twist: '🔄',
		bounce: '🏀',
		shiver: '🥶',
		spin: '🌀',
		kick: '🦵',
		pee: '💦',
		headstand: '🙃',
		faint: '😵',
		sleep: '😴',
		flip: '🤸',
		somersault: '🎢'
	};

	let actions = $state<Action[] | null>(null);
	let loadError = $state('');
	let toast = $state('');
	// The action this page started; cleared after its expected duration or on STOP.
	let running = $state<Action | null>(null);
	let runTimer: ReturnType<typeof setTimeout> | undefined;
	let toastTimer: ReturnType<typeof setTimeout> | undefined;

	let busy = $derived(
		running !== null || !!robot.status?.actions_busy || !!robot.status?.mover.busy
	);

	function showToast(text: string) {
		toast = text;
		clearTimeout(toastTimer);
		toastTimer = setTimeout(() => (toast = ''), 2500);
	}

	async function load() {
		loadError = '';
		try {
			actions = await getActions();
		} catch (e) {
			loadError = (e as Error).message;
		}
	}

	async function run(action: Action) {
		if (busy) return;
		running = action;
		try {
			const { seconds } = await runAction(action.name);
			clearTimeout(runTimer);
			runTimer = setTimeout(() => (running = null), seconds * 1000);
		} catch (e) {
			running = null;
			showToast(
				e instanceof ApiError && e.message === 'refused'
					? robot.status?.battery === 'empty'
						? 'The battery is empty'
						: 'The robot is busy'
					: (e as Error).message
			);
		}
		refresh();
	}

	function stopped() {
		clearTimeout(runTimer);
		running = null;
	}

	onMount(() => {
		load();
		return pollEvery(1000);
	});
	onDestroy(() => {
		clearTimeout(runTimer);
		clearTimeout(toastTimer);
	});
</script>

<div class="mx-auto flex max-w-md flex-col gap-4">
	<MoverState />
	{#if running}
		<p class="text-center text-xl font-bold">{ICONS[running.name] ?? '⭐'} {running.label}…</p>
	{:else if busy}
		<p class="text-center text-xl font-bold">Busy…</p>
	{/if}

	{#if actions}
		{#snippet buttons(list: Action[], cls: string)}
			<div class="grid grid-cols-2 gap-3">
				{#each list as action (action.name)}
					<button
						class="btn {cls} h-24 flex-col gap-1 text-lg"
						class:btn-active={running?.name === action.name}
						disabled={busy}
						onclick={() => run(action)}
					>
						<span class="text-3xl" aria-hidden="true">{ICONS[action.name] ?? '⭐'}</span>
						{action.label}
					</button>
				{/each}
			</div>
		{/snippet}
		{@render buttons(actions.filter((a) => !a.stunt), 'btn-primary')}
		{#if actions.some((a) => a.stunt)}
			<h2 class="mt-2 text-lg font-bold">Stunts</h2>
			<p class="text-sm opacity-70">Full power. Soft floor, clear space, and watch it.</p>
			{@render buttons(actions.filter((a) => a.stunt), 'btn-warning')}
		{/if}
	{:else if loadError}
		<div role="alert" class="alert alert-error">{loadError}</div>
		<button class="btn btn-lg" onclick={load}>Try again</button>
	{:else}
		<span class="loading loading-spinner loading-lg mx-auto"></span>
	{/if}

	<StopButton onstop={stopped} />
</div>

{#if toast}
	<div class="toast toast-center toast-top z-20">
		<div class="alert alert-warning text-lg">{toast}</div>
	</div>
{/if}
