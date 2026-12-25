import { useAction } from "./hooks";
import { useUploads } from "./uploads";

/** Adds one of the demo's photos the way a visitor would add their own. */
export function useSample() {
	const { add } = useUploads();
	const action = useAction(async (name: string) => {
		const photo = await fetch(`/api/samples/${name}`);
		if (!photo.ok) throw new Error("This sample couldn't be loaded.");
		add([new File([await photo.blob()], `${name}.jpg`, { type: "image/jpeg" })]);
	});
	return { pick: action.run, busy: action.busy, error: action.error };
}
