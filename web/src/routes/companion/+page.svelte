<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import {
		getCompanion,
		powerOff,
		setCompanion,
		type Companion,
		type CompanionSettings,
		type Mood
	} from '#lib/api.ts';
	import { pollEvery, robot } from '#lib/robot.svelte.ts';

	type Key = keyof CompanionSettings;

	const MOODS: Record<Mood, string> = {
		sleepy: '😴',
		calm: '🙂',
		curious: '🤔',
		playful: '😄',
		excited: '🤩'
	};

	const BEHAVIOURS: { key: Key; label: string; hint: string }[] = [
		{ key: 'touch', label: 'Touch reactions', hint: 'Responds when its shell is touched.' },
		{ key: 'imu', label: 'Pick-up and bump reactions', hint: 'Notices being lifted, tipped or bumped.' },
		{ key: 'light', label: 'Dark and light', hint: 'Gets sleepy in the dark, perks up in light.' },
		{ key: 'idle_motion', label: 'Idle fidgets', hint: 'Small moves now and then while waiting.' },
		{ key: 'sounds', label: 'Sounds', hint: 'Chirps and beeps to show how it feels.' },
		{ key: 'walking', label: 'Wandering', hint: 'Walks around on its own.' },
		{ key: 'voice', label: 'Voice commands', hint: 'Say "Hey Nova", then a command like "sit down".' },
		{
			key: 'doze',
			label: 'Power off when asleep',
			hint: 'Asleep and untouched for ten minutes on battery, it powers off. Touch its belly to wake it.'
		}
	];

	async function sleepNow() {
		try {
			await powerOff();
			showToast('Powering off. Touch its belly to wake it.');
		} catch (e) {
			showToast(`Couldn't power off: ${(e as Error).message}`);
		}
	}

	// First state from GET /api/companion; the shared status poll takes over after that.
	let fetched = $state<Companion | null>(null);
	// Optimistic values for toggles whose POST has not answered yet.
	let pending = $state<Partial<CompanionSettings>>({});

	let companion = $derived(robot.status?.companion ?? fetched);
	let settings = $derived(companion ? { ...companion.settings, ...pending } : null);

	let toast = $state('');
	let toastTimer: ReturnType<typeof setTimeout> | undefined;
	function showToast(text: string) {
		toast = text;
		clearTimeout(toastTimer);
		toastTimer = setTimeout(() => (toast = ''), 2500);
	}

	async function toggle(key: Key, value: boolean) {
		pending[key] = value;
		try {
			const res = await setCompanion({ [key]: value });
			fetched = res;
			if (robot.status) robot.status.companion = res;
		} catch (e) {
			showToast(`Couldn't change that: ${(e as Error).message}`);
		} finally {
			delete pending[key];
		}
	}

	const eventName = (e: string) => e.replaceAll('_', ' ');

	onMount(() => {
		getCompanion()
			.then((c) => (fetched = c))
			.catch(() => {});
		return pollEvery(1000);
	});
	onDestroy(() => clearTimeout(toastTimer));
</script>

<div class="mx-auto flex max-w-md flex-col gap-4">
	{#if companion && settings}
		<div class="card bg-base-200">
			<div class="card-body items-center gap-3 text-center">
				<span class="text-7xl" aria-hidden="true">{MOODS[companion.mood] ?? '🙂'}</span>
				<h2 class="text-2xl font-bold capitalize">{companion.mood}</h2>
				<label class="flex w-full items-center gap-3">
					<span class="text-sm">Energy</span>
					<progress class="progress progress-primary flex-1" value={companion.energy} max="1"
					></progress>
				</label>
				{#if companion.picked_up || companion.flipped || companion.resting || companion.low_battery}
					<div class="flex flex-wrap justify-center gap-2">
						{#if companion.picked_up}<span class="badge badge-info">Picked up</span>{/if}
						{#if companion.flipped}<span class="badge badge-warning">Upside down</span>{/if}
						{#if companion.resting}<span class="badge badge-neutral">Resting</span>{/if}
						{#if companion.low_battery}<span class="badge badge-error">Low battery</span>{/if}
					</div>
				{/if}
				{#if companion.last_event}
					<p class="text-base-content/60 text-sm">
						last: {eventName(companion.last_event)}
						{#if companion.last_event_ms_ago != null}
							{Math.round(companion.last_event_ms_ago / 1000)}s ago
						{/if}
					</p>
				{/if}
			</div>
		</div>

		<label class="card bg-base-200 cursor-pointer">
			<div class="card-body flex-row items-center">
				<span class="flex-1 text-xl font-bold">Companion mode</span>
				<input
					type="checkbox"
					class="toggle toggle-primary toggle-lg"
					checked={settings.enabled}
					onchange={(e) => toggle('enabled', e.currentTarget.checked)}
				/>
			</div>
		</label>

		<ul class="list rounded-box bg-base-200" class:opacity-50={!settings.enabled}>
			{#each BEHAVIOURS as b (b.key)}
				<li>
					<label class="list-row cursor-pointer items-center">
						<div class="list-col-grow">
							<div class="text-lg">{b.label}</div>
							<div class="text-base-content/60 text-sm">{b.hint}</div>
						</div>
						<input
							type="checkbox"
							class="toggle toggle-lg"
							checked={settings[b.key]}
							onchange={(e) => toggle(b.key, e.currentTarget.checked)}
						/>
					</label>
				</li>
			{/each}
		</ul>

		<button class="btn btn-outline btn-lg" onclick={sleepNow}>Power off now</button>
	{:else if robot.status && !robot.status.companion}
		<div role="alert" class="alert alert-warning">This robot doesn't report companion mode.</div>
	{:else}
		<span class="loading loading-spinner loading-lg mx-auto"></span>
	{/if}
</div>

{#if toast}
	<div class="toast toast-center toast-top z-20">
		<div class="alert alert-warning text-lg">{toast}</div>
	</div>
{/if}
