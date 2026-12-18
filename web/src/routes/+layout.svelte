<script lang="ts">
	import './layout.css';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { batteryPercent } from '#lib/api.ts';
	import { robot, startPolling } from '#lib/robot.svelte.ts';

	let { children } = $props();

	// Tab icons are 24x24 stroke paths.
	const tabs = [
		{ href: '/drive', label: 'Drive', icon: 'M12 3v18M3 12h18M12 3l-3 3m3-3 3 3M12 21l-3-3m3 3 3-3' },
		{ href: '/actions', label: 'Actions', icon: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z' },
		{ href: '/companion', label: 'Companion', icon: 'M12 21s-7-4.5-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 11c0 5.5-7 10-7 10z' },
		{ href: '/settings', label: 'Settings', icon: 'M4 6h16M4 12h16M4 18h16M8 4v4M16 10v4M10 16v4' }
	];

	let battery = $derived(robot.status ? batteryPercent(robot.status.battery_mv) : null);

	onMount(startPolling);
</script>

<div class="flex min-h-dvh flex-col">
	<header class="navbar sticky top-0 z-10 bg-base-200 px-4">
		<div class="flex-1 truncate text-lg font-bold">
			{robot.status?.name ?? 'Kung Fu Turtle'}
		</div>
		{#if !robot.online}
			<span class="badge badge-warning">offline</span>
		{:else if battery !== null}
			<span class="badge badge-lg" class:badge-error={robot.status?.battery !== 'ok'}>
				{robot.status?.charging ? 'charging ' : robot.status?.battery === 'ok' ? '' : `${robot.status?.battery} `}{battery}%
			</span>
		{/if}
	</header>

	<main class="flex-1 p-4 pb-24">
		{@render children()}
	</main>

	<nav class="dock dock-lg bg-base-200">
		{#each tabs as tab (tab.href)}
			<a href={tab.href} class:dock-active={page.url.pathname.startsWith(tab.href)}>
				<svg class="size-6" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
					stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
					<path d={tab.icon} />
				</svg>
				<span class="dock-label">{tab.label}</span>
			</a>
		{/each}
	</nav>
</div>
