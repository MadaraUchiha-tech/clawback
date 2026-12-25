import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, type Me, take } from "../api";

export function useMe() {
	return useQuery({
		queryKey: ["me"],
		queryFn: () =>
			take(api.GET("/api/me")).catch((error: unknown): Me | null => {
				if (error instanceof ApiError && error.status === 401) return null;
				throw error;
			}),
		staleTime: 5 * 60_000,
	});
}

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
	return { run: action.mutate, busy: action.isPending, error: action.error, reset: action.reset };
}

export function useDecision() {
	return useAction(({ id, state }: { id: string; state: "claimed" | "dropped" }) =>
		take(api.POST("/api/problems/{problem}", { params: { path: { problem: id } }, body: { state } })),
	);
}
