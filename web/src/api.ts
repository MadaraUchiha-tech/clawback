import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type Invoice = Schemas["Invoice"];
export type Line = Schemas["Line"];
export type Problem = Schemas["Problem"];
export type Claim = Schemas["Claim"];
export type Card = Schemas["Card"];
export type Me = Schemas["Me"];
export type Letter = Schemas["Letter"];

export class ApiError extends Error {
	constructor(
		message: string,
		readonly status: number,
	) {
		super(message);
	}
}

export const api = createClient<paths>({ credentials: "same-origin" });

type Result<T> = { data?: T; error?: unknown; response: Response };

/** The answer, or an error with the message that the server wrote for the person. */
export async function take<T>(request: Promise<Result<T>>): Promise<T> {
	let result: Result<T>;
	try {
		result = await request;
	} catch {
		throw new ApiError("You seem to be offline. Nothing was lost, try again in a moment.", 0);
	}
	if (result.response.ok) return result.data as T;
	const message = (result.error as { message?: unknown } | undefined)?.message;
	const fallback = `Something went wrong on our side (${result.response.status}).`;
	throw new ApiError(typeof message === "string" ? message : fallback, result.response.status);
}

export const pageUrl = (document: string, number: number) => `/api/documents/${document}/pages/${number}`;
