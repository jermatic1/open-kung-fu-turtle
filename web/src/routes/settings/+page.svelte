<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import {
		batteryPercent,
		calibrateImu,
		deleteRecording,
		forgetWifi,
		joinWifi,
		listRecordings,
		recordingUrl,
		recordStatus,
		scanWifi,
		setHotspot,
		startRecording,
		type Network,
		type Recording,
		type RecordStatus
	} from '#lib/api.ts';
	import { pollEvery, robot, refresh } from '#lib/robot.svelte.ts';

	let status = $derived(robot.status);
	let wifi = $derived(status?.wifi);

	let networks = $state<Network[] | null>(null);
	let scanning = $state(false);
	let chosen = $state<Network | null>(null);
	let key = $state('');
	let message = $state('');

	let apName = $state('');
	let apKey = $state('');

	// While a join is in progress, refresh status every second to show the outcome.
	let joinTimer: ReturnType<typeof setInterval> | undefined;
	function watchJoin() {
		clearInterval(joinTimer);
		joinTimer = setInterval(async () => {
			await refresh();
			if (robot.status?.wifi.join?.state !== 'connecting') clearInterval(joinTimer);
		}, 1000);
	}
	onDestroy(() => {
		clearInterval(joinTimer);
		clearInterval(recTimer);
	});

	// Live roll/pitch for the tilt card.
	onMount(() => pollEvery(1000));
	let imu = $derived(status?.imu);
	let calibrating = $state(false);

	async function calibrate() {
		calibrating = true;
		await act(calibrateImu, 'Tilt calibrated.');
		calibrating = false;
	}

	const deg = (v: number | null | undefined) => (v == null ? '–' : `${v.toFixed(1)}°`);

	// Recordings (owner tool): loaded when the section is first opened.
	let recordings = $state<Recording[] | null>(null);
	let rec = $state<RecordStatus | null>(null);
	let recName = $state('');
	let recSeconds = $state(10);
	let recTimer: ReturnType<typeof setInterval> | undefined;

	async function loadRecordings() {
		try {
			[recordings, rec] = await Promise.all([listRecordings(), recordStatus()]);
			if (rec.running) watchRecording();
		} catch (e) {
			message = (e as Error).message;
		}
	}

	function watchRecording() {
		clearInterval(recTimer);
		recTimer = setInterval(async () => {
			try {
				rec = await recordStatus();
			} catch {
				return;
			}
			if (!rec.running) {
				clearInterval(recTimer);
				recordings = await listRecordings().catch(() => recordings);
			}
		}, 500);
	}

	async function record() {
		const name = recName.trim();
		await act(() => startRecording(name, recSeconds), `Recording ${name}…`);
		rec = await recordStatus().catch(() => rec);
		watchRecording();
	}

	function remove(name: string) {
		if (!confirm(`Delete recording ${name}?`)) return;
		act(() => deleteRecording(name), `Deleted ${name}.`).then(loadRecordings);
	}

	async function act(fn: () => Promise<unknown>, done: string) {
		message = '';
		try {
			await fn();
			message = done;
			await refresh();
		} catch (e) {
			message = (e as Error).message;
		}
	}

	async function scan() {
		scanning = true;
		message = '';
		try {
			networks = await scanWifi();
		} catch (e) {
			message = (e as Error).message;
		} finally {
			scanning = false;
		}
	}

	async function join() {
		if (!chosen) return;
		const ssid = chosen.ssid;
		await act(() => joinWifi(ssid, key), `Joining ${ssid}…`);
		chosen = null;
		key = '';
		watchJoin();
	}

	function forget() {
		if (confirm('Forget the home network? The robot will start its hotspot.'))
			act(forgetWifi, 'Home network forgotten.');
	}

	function saveHotspot() {
		const opts: { ssid?: string; key?: string } = {};
		if (apName) opts.ssid = apName;
		if (apKey) opts.key = apKey;
		act(() => setHotspot(opts), 'Hotspot saved.').then(() => {
			apName = '';
			apKey = '';
		});
	}

	function bars(rssi: number) {
		return rssi > -60 ? 'strong' : rssi > -75 ? 'fair' : 'weak';
	}
</script>

<div class="mx-auto flex max-w-md flex-col gap-4">
	{#if message}
		<div role="alert" class="alert">{message}</div>
	{/if}

	<section class="card bg-base-200">
		<div class="card-body">
			<h2 class="card-title">Robot</h2>
			{#if status && wifi}
				<dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
					<dt class="opacity-60">Name</dt><dd>{status.name}</dd>
					<dt class="opacity-60">Version</dt><dd>{status.version}</dd>
					<dt class="opacity-60">Battery</dt>
					<dd>
						{batteryPercent(status.battery_mv)}% ({status.battery_mv} mV){status.charging
							? ', charging'
							: ''}
					</dd>
					<dt class="opacity-60">Code</dt>
					<dd>{status.running ? 'running' : 'idle'}{status.error ? ` (${status.error})` : ''}</dd>
					<dt class="opacity-60">Home Wi-Fi</dt>
					<dd>
						{#if wifi.sta.ssid}
							{wifi.sta.ssid}, {wifi.sta.connected
								? `${wifi.sta.ip} (${wifi.sta.rssi} dBm)`
								: 'not connected'}
						{:else}
							none
						{/if}
					</dd>
					<dt class="opacity-60">Hotspot</dt>
					<dd>
						{wifi.ap.on ? 'on' : 'off'}, {wifi.ap.ssid} ({wifi.ap.open ? 'open' : 'password'}),
						{wifi.ap.ip}
					</dd>
					{#if wifi.join}
						<dt class="opacity-60">Last join</dt>
						<dd>
							{wifi.join.ssid}: {wifi.join.state}{wifi.join.ip ? ` (${wifi.join.ip})` : ''}{wifi
								.join.error
								? ` (${wifi.join.error})`
								: ''}
						</dd>
					{/if}
				</dl>
			{:else}
				<p class="opacity-60">{robot.online ? 'Loading…' : 'Robot not reachable.'}</p>
			{/if}
		</div>
	</section>

	<section class="card bg-base-200">
		<div class="card-body gap-3">
			<h2 class="card-title">Home Wi-Fi</h2>
			{#if chosen}
				<p class="text-lg font-bold">{chosen.ssid}</p>
				{#if chosen.secure}
					<input class="input input-lg w-full" type="password" placeholder="Wi-Fi password"
						autocomplete="off" bind:value={key} />
				{/if}
				<button class="btn btn-primary btn-lg" onclick={join}>Connect</button>
				<button class="btn btn-lg" onclick={() => (chosen = null)}>Back</button>
			{:else}
				<button class="btn btn-lg" onclick={scan} disabled={scanning}>
					{#if scanning}<span class="loading loading-spinner"></span>{/if}
					Find networks
				</button>
				{#if networks}
					<ul class="list rounded-box bg-base-100">
						{#each networks as n (n.ssid)}
							<li>
								<button class="list-row w-full items-center text-left" onclick={() => (chosen = n)}>
									<span class="list-col-grow truncate text-lg">{n.ssid}</span>
									<span class="opacity-60">{bars(n.rssi)}{n.secure ? ', locked' : ''}</span>
								</button>
							</li>
						{:else}
							<li class="list-row opacity-60">No networks found.</li>
						{/each}
					</ul>
				{/if}
				{#if wifi?.sta.ssid}
					<button class="btn btn-error btn-outline btn-lg" onclick={forget}>
						Forget {wifi.sta.ssid}
					</button>
				{/if}
			{/if}
		</div>
	</section>

	<section class="card bg-base-200">
		<div class="card-body gap-3">
			<h2 class="card-title">Hotspot</h2>
			<input class="input input-lg w-full" placeholder={wifi?.ap.ssid ?? 'Hotspot name'}
				bind:value={apName} />
			<input class="input input-lg w-full" type="password" autocomplete="off"
				placeholder="New password (8+ characters)" bind:value={apKey} />
			<button class="btn btn-primary btn-lg" onclick={saveHotspot} disabled={!apName && !apKey}>
				Save hotspot
			</button>
			<button class="btn btn-lg" onclick={() => act(() => setHotspot({ ssid: '', key: '' }), 'Hotspot reset.')}>
				Reset name, make open
			</button>
		</div>
	</section>

	<section class="card bg-base-200">
		<div class="card-body gap-3">
			<h2 class="card-title">Tilt calibration</h2>
			<p>Place the robot on a flat surface and keep it still.</p>
			{#if imu?.running}
				<p class="text-lg">Roll {deg(imu.roll)}, pitch {deg(imu.pitch)}</p>
			{:else}
				<p class="opacity-60">Tilt sensor not running.</p>
			{/if}
			<button class="btn btn-primary btn-lg" onclick={calibrate} disabled={calibrating}>
				{#if calibrating}<span class="loading loading-spinner"></span>{/if}
				Calibrate
			</button>
		</div>
	</section>

	<a class="btn btn-lg" href="/sensors">Live sensors</a>

	<details class="collapse collapse-arrow bg-base-200"
		ontoggle={(e) => e.currentTarget.open && !recordings && loadRecordings()}>
		<summary class="collapse-title font-semibold">Recordings (owner)</summary>
		<div class="collapse-content flex flex-col gap-3">
			<input class="input input-lg w-full" placeholder="Recording name" bind:value={recName} />
			<label class="input input-lg w-full">
				<span class="label">Seconds</span>
				<input type="number" min="1" bind:value={recSeconds} />
			</label>
			<button class="btn btn-primary btn-lg" onclick={record}
				disabled={!recName.trim() || recSeconds <= 0 || rec?.running}>
				Start recording
			</button>
			{#if rec?.running}
				<p class="flex items-center gap-2">
					<span class="loading loading-ring"></span>
					Recording {rec.name}: {Math.floor(rec.elapsed_ms / 1000)} s
				</p>
			{/if}
			{#if recordings}
				<ul class="list rounded-box bg-base-100">
					{#each recordings as r (r.name)}
						<li class="list-row items-center">
							<span class="list-col-grow truncate">{r.name}</span>
							<span class="opacity-60">{Math.ceil(r.bytes / 1024)} KB</span>
							<a class="btn btn-sm" href={recordingUrl(r.name)} download={`${r.name}.csv`}>Download</a>
							<button class="btn btn-sm btn-error btn-outline" onclick={() => remove(r.name)}>Delete</button>
						</li>
					{:else}
						<li class="list-row opacity-60">No recordings.</li>
					{/each}
				</ul>
			{/if}
		</div>
	</details>
</div>
