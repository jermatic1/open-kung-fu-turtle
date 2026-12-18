import tailwindcss from '@tailwindcss/vite';
import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

// The robot serves the API; in development Vite serves the app and proxies /api to it.
// Defaults to the robot's own hotspot address.
const robot = `http://${process.env.ROBOT_HOST ?? '192.168.4.1'}`;

export default defineConfig({
	plugins: [
		tailwindcss(),
		sveltekit({
			compilerOptions: {
				runes: ({ filename }) =>
					filename.split(/[/\\]/).includes('node_modules') ? undefined : true
			},
			// A single-page app: the robot serves index.html for any path it does not know.
			adapter: adapter({ fallback: 'index.html' })
		})
	],
	server: {
		proxy: { '/api': robot }
	}
});
