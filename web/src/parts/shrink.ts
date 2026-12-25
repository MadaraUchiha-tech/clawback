const LONGEST = 2200;

/** Phone photos are large and kitchens have bad reception, so the photo is made smaller before it's sent. */
export async function shrink(file: File): Promise<Blob> {
	if (!file.type.startsWith("image/")) return file;
	try {
		const picture = await createImageBitmap(file, { imageOrientation: "from-image" });
		const scale = Math.min(1, LONGEST / Math.max(picture.width, picture.height));
		if (scale === 1 && file.type === "image/jpeg" && file.size < 1_400_000) return file;
		const canvas = new OffscreenCanvas(Math.round(picture.width * scale), Math.round(picture.height * scale));
		canvas.getContext("2d")?.drawImage(picture, 0, 0, canvas.width, canvas.height);
		return await canvas.convertToBlob({ type: "image/jpeg", quality: 0.86 });
	} catch {
		return file; // the server says what is wrong with it
	}
}
