import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, type Me, take } from "../api";
import { setClock } from "../clock";

export function useMe() {
	return useQuery({
		queryKey: ["me"],
		queryFn: () =>
			take(api.GET("/api/me"))
				.then((me) => {
					setClock(me.now);
					return me;
				})
				.catch((error: unknown): Me | null => {
					if (error instanceof ApiError && error.status === 401) return null;
					throw error;
				}),
		staleTime: 5 * 60_000,
	});
}

/** What this server offers. Not every one has a demo or can send email. */
export const useSite = () =>
	useQuery({
		queryKey: ["site"],
		queryFn: () => take(api.GET("/api/site")),
		staleTime: Number.POSITIVE_INFINITY,
	});

/** For pages behind the sign-in, where there always is somebody. */
export function useCurrency(): string {
	return useMe().data?.currency ?? "GBP";
}

export function useIsOwner(): boolean {
	return useMe().data?.role === "owner";
}

export const useInbox = () => useQuery({ queryKey: ["inbox"], queryFn: () => take(api.GET("/api/inbox")) });

/** Something a person does. Afterwards everything on the screen is fetched again, because claims, deadlines and
 *  totals all depend on each other. */
export function useAction<Input, Output>(
	work: (input: Input) => Promise<Output>,
	done?: (output: Output) => void,
) {
	const queries = useQueryClient();
	const action = useMutation({
		mutationFn: work,
		onSuccess: async (output) => {
			done?.(output);
			await queries.invalidateQueries();
		},
	});
	return { run: action.mutate, busy: action.isPending, error: action.error, count: action.submittedAt };
}

export function useDecision() {
	return useAction(({ id, state }: { id: string; state: "claimed" | "dropped" }) =>
		take(api.POST("/api/problems/{problem}", { params: { path: { problem: id } }, body: { state } })),
	);
}
