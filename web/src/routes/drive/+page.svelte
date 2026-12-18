<script lang="ts">
	// Joystick driving. While held (finger or arrow keys), the current x,y is sent every
	// 200 ms; the robot stops by itself 0.8 s after the last one, so a lost connection
	// or closed tab cannot leave it walking. Release sends one explicit stop.
	import { onMount } from 'svelte';
	import { drive } from '#lib/api.ts';
	import { clampToCircle, stickValue } from '#lib/stick.ts';
	import { pollEvery } from '#lib/robot.svelte.ts';
	import MoverState from '#lib/MoverState.svelte';
	import StopButton from '#lib/StopButton.svelte';

	const SEND_MS = 200;
	const KNOB = 0.36; // knob diameter as a fraction of the pad

	let padSize = $state(0);
	let travel = $derived((padSize * (1 - KNOB)) / 2);

	let value = $state({ x: 0, y: 0 });
	let knob = $state({ dx: 0, dy: 0 }); // px from centre
	let pointerId: number | null = null;
	const keys = new Set<string>();

	let timer: ReturnType<typeof setInterval> | undefined;
	let sending = false;
	let error = $state('');

	async function send() {
		if (sending) return; // don't queue requests behind a slow reply
		sending = true;
		try {
			await drive(value.x, value.y);
			error = '';
		} catch (e) {
			error = (e as Error).message;
		} finally {
			sending = false;
		}
	}

	function begin() {
		if (timer) return;
		send();
		timer = setInterval(send, SEND_MS);
	}

	/** Stops sending; `zero` sends one explicit stop (skipped when STOP goes limp instead). */
	function end(zero = true) {
		if (!timer) return;
		clearInterval(timer);
		timer = undefined;
		value = { x: 0, y: 0 };
		knob = { dx: 0, dy: 0 };
		if (zero) drive(0, 0).catch(() => {});
	}

	function track(e: PointerEvent, pad: HTMLElement) {
		const r = pad.getBoundingClientRect();
		const dx = e.clientX - (r.left + r.width / 2);
		const dy = e.clientY - (r.top + r.height / 2);
		knob = clampToCircle(dx, dy, travel);
		value = stickValue(dx, dy, travel);
	}

	function down(e: PointerEvent) {
		if (pointerId !== null) return;
		const pad = e.currentTarget as HTMLElement;
		pointerId = e.pointerId;
		pad.setPointerCapture(e.pointerId);
		track(e, pad);
		begin();
	}

	function move(e: PointerEvent) {
		if (e.pointerId === pointerId) track(e, e.currentTarget as HTMLElement);
	}

	function up(e: PointerEvent) {
		if (e.pointerId !== pointerId) return;
		pointerId = null;
		end();
	}

	const ARROWS = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'];

	function fromKeys() {
		const x = (keys.has('ArrowRight') ? 1 : 0) - (keys.has('ArrowLeft') ? 1 : 0);
		const y = (keys.has('ArrowUp') ? 1 : 0) - (keys.has('ArrowDown') ? 1 : 0);
		value = { x, y };
		const m = Math.hypot(x, y) || 1;
		knob = { dx: (x / m) * travel, dy: (-y / m) * travel };
	}

	function keydown(e: KeyboardEvent) {
		if (!ARROWS.includes(e.key) || pointerId !== null) return;
		if (e.target instanceof HTMLInputElement) return;
		e.preventDefault();
		keys.add(e.key);
		fromKeys();
		begin();
	}

	function keyup(e: KeyboardEvent) {
		if (!keys.delete(e.key)) return;
		if (keys.size) fromKeys();
		else end();
	}

	function release(zero = true) {
		keys.clear();
		pointerId = null;
		end(zero);
	}

	onMount(() => {
		const stopPolling = pollEvery(1000);
		const hidden = () => document.hidden && release();
		document.addEventListener('visibilitychange', hidden);
		return () => {
			document.removeEventListener('visibilitychange', hidden);
			stopPolling();
			release();
		};
	});
</script>

<svelte:window onkeydown={keydown} onkeyup={keyup} onblur={() => release()} />

<div class="mx-auto flex max-w-md flex-col gap-6">
	<MoverState />
	<div
		class="relative aspect-square w-full touch-none rounded-full border-4 border-base-300 bg-base-200 select-none"
		role="application"
		aria-label="Joystick: drag, or use the arrow keys"
		bind:clientWidth={padSize}
		onpointerdown={down}
		onpointermove={move}
		onpointerup={up}
		onpointercancel={up}
		onlostpointercapture={up}
	>
		<div
			class="pointer-events-none absolute rounded-full bg-primary shadow-lg"
			style:width="{KNOB * 100}%"
			style:height="{KNOB * 100}%"
			style:left="calc(50% + {knob.dx}px)"
			style:top="calc(50% + {knob.dy}px)"
			style:translate="-50% -50%"
		></div>
	</div>
	{#if error}
		<p class="text-center text-error">{error}</p>
	{/if}
	<StopButton onstop={() => release(false)} />
</div>
