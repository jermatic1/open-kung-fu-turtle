<script lang="ts">
	// One-line summary of what the legs are doing, plus a warning when a leg faulted.
	import { robot } from './robot.svelte.ts';

	let mover = $derived(robot.status?.mover);

	let label = $derived.by(() => {
		if (!robot.online) return 'offline';
		if (!mover) return '…';
		if (mover.fault) return 'FAULT';
		if (mover.program === 'walk') return 'walking';
		if (mover.program === 'frames') return 'moving';
		if (mover.holding) return 'holding';
		return 'limp';
	});

	let fault = $derived.by(() => {
		const f = mover?.fault;
		if (!f) return null;
		if (typeof f === 'string') return f;
		const legs = f.flatMap((stalled, i) => (stalled ? [i + 1] : []));
		return legs.length ? `Leg ${legs.join(', ')} stuck.` : 'A leg is stuck.';
	});
</script>

{#if fault}
	<div role="alert" class="alert alert-warning text-lg">
		<span><strong>Legs stopped:</strong> {fault} Press STOP, check the robot, then try again.</span>
	</div>
{/if}
<p class="text-center text-base-content/60">
	Legs: <span class:text-error={label === 'FAULT'} class="font-bold">{label}</span>
</p>
