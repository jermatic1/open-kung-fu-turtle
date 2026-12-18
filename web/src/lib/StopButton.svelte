<script lang="ts">
	// The big red emergency stop: the legs go limp.
	import { stop } from './api.ts';
	import { refresh } from './robot.svelte.ts';

	let { onstop }: { onstop?: () => void } = $props();
	let failed = $state(false);

	async function press() {
		onstop?.();
		try {
			await stop();
			failed = false;
		} catch {
			failed = true;
		}
		refresh();
	}
</script>

<button class="btn btn-error h-24 w-full text-3xl font-black" onclick={press}>
	STOP
</button>
{#if failed}
	<p class="text-center text-error">Stop did not reach the robot.</p>
{/if}
