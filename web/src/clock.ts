/** The time at the business. The sample restaurant stays on 15 December, because the dates on its papers can't move. */

let ahead = 0;

export function setClock(serverNow: string): void {
	const difference = new Date(serverNow).getTime() - Date.now();
	ahead = Math.abs(difference) > 3_600_000 ? difference : 0; // small differences are slow networks and wrong clocks
}

export const now = (): number => Date.now() + ahead;
