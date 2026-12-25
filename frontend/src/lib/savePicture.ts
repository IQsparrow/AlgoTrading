/** Downloads a chart as PNG with a line of text above it, so the picture says on its own what it shows. */
export function savePicture(source: HTMLCanvasElement, title: string, name: string, colours: { empty: string; text: string; font: string }): void {
  const dpr = window.devicePixelRatio || 1;
  const head = Math.round(30 * dpr);
  const copy = document.createElement("canvas");
  copy.width = source.width;
  copy.height = source.height + head;
  const ctx = copy.getContext("2d");
  if (ctx === null) return;
  ctx.fillStyle = colours.empty;
  ctx.fillRect(0, 0, copy.width, copy.height);
  ctx.fillStyle = colours.text;
  ctx.font = `${12 * dpr}px ${colours.font}`;
  ctx.textBaseline = "middle";
  ctx.fillText(title, 8 * dpr, head / 2);
  ctx.drawImage(source, 0, head);
  copy.toBlob((blob) => {
    if (blob === null) return;
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = name;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
  }, "image/png");
}
