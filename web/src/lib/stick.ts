// Joystick geometry, kept pure so it is easy to reason about and test.

export const DEAD_ZONE = 0.1;

/** Clamps a pointer offset (px, screen axes) to a circle of `radius`. */
export function clampToCircle(dx: number, dy: number, radius: number) {
	const d = Math.hypot(dx, dy);
	return d <= radius ? { dx, dy } : { dx: (dx / d) * radius, dy: (dy / d) * radius };
}

/** Turns a pointer offset from the pad centre into drive values in -1..1, y positive
 * = up/forward. Inside the dead zone it returns 0,0; outside, the magnitude is rescaled
 * so movement starts smoothly from 0 at the dead-zone edge. */
export function stickValue(dx: number, dy: number, radius: number): { x: number; y: number } {
	if (radius <= 0) return { x: 0, y: 0 };
	const c = clampToCircle(dx, dy, radius);
	const x = c.dx / radius;
	const y = -c.dy / radius;
	const m = Math.hypot(x, y);
	if (m < DEAD_ZONE) return { x: 0, y: 0 };
	const k = (m - DEAD_ZONE) / (1 - DEAD_ZONE) / m;
	const round = (v: number) => Math.round(v * 100) / 100 || 0;
	return { x: round(x * k), y: round(y * k) };
}
