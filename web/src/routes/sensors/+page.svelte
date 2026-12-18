<script lang="ts">
	// Live sensor readout for the owner: touch pads, light, IMU and recent events.
	import { onMount } from 'svelte';
	import { getSensors, type Sensors } from '#lib/api.ts';

	const POLL_MS = 200;

	let s = $state<Sensors | null>(null);
	let online = $state(true);

	type Range = { min: number; max: number } | null;
	let touchRange = $state<Range[]>([]);
	let lightRange = $state<Range>(null);

	const widen = (r: Range, v: number): Range =>
		r ? { min: Math.min(r.min, v), max: Math.max(r.max, v) } : { min: v, max: v };

	function record(next: Sensors) {
		touchRange = next.touch.map((p, i) => widen(touchRange[i] ?? null, p.raw));
		lightRange = widen(lightRange, next.light.raw);
	}

	// Chained timeouts so a slow reply never overlaps the next request.
	onMount(() => {
		let alive = true;
		let timer: ReturnType<typeof setTimeout> | undefined;
		async function tick() {
			try {
				const next = await getSensors();
				if (!alive) return;
				s = next;
				online = true;
				record(next);
			} catch {
				online = false;
			}
			if (alive) timer = setTimeout(tick, POLL_MS);
		}
		tick();
		return () => {
			alive = false;
			clearTimeout(timer);
		};
	});

	const fmt = (v: number | null | undefined, d = 2) => (v == null ? '–' : v.toFixed(d));
	const clamp01 = (v: number) => Math.max(0, Math.min(1, v));
	const pct = (v: number) => `${(clamp01(v) * 100).toFixed(1)}%`;

	const LIGHT_MAX = 4095;
	// Log scale so changes near the dark end stay visible.
	const lightPos = (raw: number) => Math.log1p(Math.max(0, raw)) / Math.log1p(LIGHT_MAX);

	let gyroMag = $derived(s ? Math.hypot(s.imu.gx, s.imu.gy, s.imu.gz) : 0);
	// lin bar spans a bit past the larger threshold.
	let linMax = $derived(s ? Math.max(s.thresh.bump_g, s.thresh.pick_acc_g) * 1.5 : 1);
	let gyroMax = $derived(s ? s.thresh.pick_gyro_dps * 2 : 1);

	const imuRows: [string, (keyof Sensors['imu'])[], number][] = [
		['accel g', ['ax', 'ay', 'az'], 3],
		['gyro °/s', ['gx', 'gy', 'gz'], 1],
		['roll / pitch °', ['roll', 'pitch'], 1],
		['e', ['ex', 'ey', 'ez'], 3]
	];

	const ago = (ms: number) => `${(ms / 1000).toFixed(1)} s ago`;
</script>

{#snippet mark(at: number, cls: string)}
	<div class="absolute inset-y-0 w-0.5 {cls}" style:left={pct(at)}></div>
{/snippet}

<div class="flex flex-col gap-4 font-mono">
	<div class="flex flex-wrap items-center gap-2 font-sans">
		<a class="btn btn-sm" href="/settings">Back</a>
		<span class="font-mono tabular-nums">t {s ? s.t_ms : '–'} ms</span>
		{#if !online}<span class="badge badge-warning">offline</span>{/if}
		{#if s}
			{#if s.flags.picked_up}<span class="badge badge-info">picked up</span>{/if}
			{#if s.flags.flipped}<span class="badge badge-error">flipped</span>{/if}
			{#if s.flags.walking}<span class="badge badge-primary">walking</span>{/if}
			{#if s.flags.moving}<span class="badge badge-secondary">moving</span>{/if}
			{#if !s.flags.warm}<span class="badge badge-ghost">warming up</span>{/if}
			{#if s.imu.dead}<span class="badge badge-warning">dead axis {s.imu.dead}</span>{/if}
		{/if}
	</div>

	{#if !s}
		<p class="font-sans opacity-60">{online ? 'Loading…' : 'Robot not reachable.'}</p>
	{:else}
		<div class="grid gap-4 sm:grid-cols-2">
			{#each s.touch as pad, i (i)}
				{@const zMax = 2 * s.thresh.touch_z}
				{@const range = touchRange[i]}
				<section class="card bg-base-200" class:ring-4={pad.on} class:ring-success={pad.on}>
					<div class="card-body gap-2">
						<div class="flex items-center justify-between font-sans">
							<h2 class="card-title">Touch {i + 1}</h2>
							{#if pad.on}<span class="badge badge-success badge-lg font-bold">TOUCHED</span>{/if}
						</div>
						<p class="text-4xl tabular-nums">{pad.raw}</p>
						<p class="tabular-nums">mean {fmt(pad.mean, 1)} · z {fmt(pad.z, 2)}</p>
						<div class="relative h-4 rounded bg-base-300">
							{#if pad.z != null}
								{@const at = (pad.z + zMax) / (2 * zMax)}
								<div class="absolute inset-y-0 rounded {pad.on ? 'bg-success' : 'bg-primary'}"
									style:left={pct(Math.min(at, 0.5))} style:width={pct(Math.abs(at - 0.5))}></div>
							{/if}
							{@render mark(0.5, 'bg-base-content/40')}
							{@render mark((s.thresh.touch_z + zMax) / (2 * zMax), 'bg-error')}
							{@render mark((-s.thresh.touch_z + zMax) / (2 * zMax), 'bg-error')}
						</div>
						<p class="text-xs opacity-60">±{fmt(zMax, 1)} z, threshold ±{fmt(s.thresh.touch_z, 1)}</p>
						<div class="flex items-center justify-between">
							<span class="tabular-nums">
								min {range?.min ?? '–'} · max {range?.max ?? '–'} · Δ {range ? range.max - range.min : '–'}
							</span>
							<button class="btn btn-xs font-sans" onclick={() => (touchRange[i] = null)}>reset</button>
						</div>
					</div>
				</section>
			{/each}
		</div>

		<section class="card bg-base-200">
			<div class="card-body gap-2">
				<div class="flex flex-wrap items-center gap-2 font-sans">
					<h2 class="card-title flex-1">Light</h2>
					<span class="badge" class:badge-success={s.light.accepted}>
						{s.light.accepted ? 'accepted' : 'rejected'}
					</span>
					{#if s.light.dark}<span class="badge badge-neutral">dark</span>{/if}
				</div>
				<p class="text-4xl tabular-nums">{s.light.raw}</p>
				<div class="relative h-4 rounded bg-base-300">
					<div class="absolute inset-y-0 left-0 rounded bg-warning" style:width={pct(lightPos(s.light.raw))}></div>
					{@render mark(lightPos(s.thresh.light_floor), 'bg-error')}
					{#if s.light.ref != null}{@render mark(lightPos(s.light.ref), 'bg-info')}{/if}
				</div>
				<p class="text-xs opacity-60">log scale 0..{LIGHT_MAX}; red floor {s.thresh.light_floor}, blue ref</p>
				<p class="tabular-nums">
					smoothed {fmt(s.light.smoothed, 1)} · ref {fmt(s.light.ref, 1)} · led {s.light.led}
				</p>
				<div class="flex items-center justify-between">
					<span class="tabular-nums">
						min {lightRange?.min ?? '–'} · max {lightRange?.max ?? '–'} · Δ {lightRange
							? lightRange.max - lightRange.min
							: '–'}
					</span>
					<button class="btn btn-xs font-sans" onclick={() => (lightRange = null)}>reset</button>
				</div>
			</div>
		</section>

		<section class="card bg-base-200">
			<div class="card-body gap-2">
				<h2 class="card-title font-sans">IMU</h2>
				<table class="table table-sm tabular-nums">
					<tbody>
						{#each imuRows as [label, keys, d] (label)}
							<tr>
								<th class="font-sans">{label}</th>
								{#each keys as k (k)}
									<td class="text-right">{fmt(s.imu[k] as number, d)}</td>
								{/each}
								{#if keys.length < 3}<td></td>{/if}
							</tr>
						{/each}
					</tbody>
				</table>
				<p class="tabular-nums">lin {fmt(s.imu.lin, 3)} g</p>
				<div class="relative h-4 rounded bg-base-300">
					<div class="absolute inset-y-0 left-0 rounded bg-primary" style:width={pct(s.imu.lin / linMax)}></div>
					{@render mark(s.thresh.bump_g / linMax, 'bg-warning')}
					{@render mark(s.thresh.pick_acc_g / linMax, 'bg-error')}
				</div>
				<p class="text-xs opacity-60">
					yellow bump {fmt(s.thresh.bump_g, 2)} g, red pick-up {fmt(s.thresh.pick_acc_g, 2)} g
				</p>
				<p class="tabular-nums">|gyro| {fmt(gyroMag, 1)} °/s</p>
				<div class="relative h-4 rounded bg-base-300">
					<div class="absolute inset-y-0 left-0 rounded bg-primary" style:width={pct(gyroMag / gyroMax)}></div>
					{@render mark(s.thresh.pick_gyro_dps / gyroMax, 'bg-error')}
				</div>
				<p class="text-xs opacity-60">red pick-up {fmt(s.thresh.pick_gyro_dps, 0)} °/s</p>
			</div>
		</section>

		<section class="card bg-base-200">
			<div class="card-body gap-2">
				<h2 class="card-title font-sans">Events</h2>
				<ul class="tabular-nums">
					{#each s.events as [msAgo, name], i (i)}
						<li class="flex justify-between"><span>{name}</span><span class="opacity-60">{ago(msAgo)}</span></li>
					{:else}
						<li class="font-sans opacity-60">No events yet.</li>
					{/each}
				</ul>
			</div>
		</section>
	{/if}
</div>
