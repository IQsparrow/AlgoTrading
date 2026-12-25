import { Button } from "../ui/Button";
import type { useHeatChart } from "./useHeatChart";

interface Props { chart: Pick<ReturnType<typeof useHeatChart>, "zoomBy" | "live" | "pause" | "goLive" | "shown">; replay?: boolean; onSave: () => void }

/** Zoom, pause and save, under every heatmap's controls. */
export function HeatButtons({ chart: { zoomBy, live, pause, goLive, shown }, replay = false, onSave }: Props) {
  return (
    <div className="of-heat-buttons">
      <Button aria-label="Show less time" onClick={() => zoomBy(0.7, 1)}>Time +</Button>
      <Button aria-label="Show more time" onClick={() => zoomBy(1.4, 1)}>Time −</Button>
      <Button aria-label="Show fewer prices" onClick={() => zoomBy(1, 0.7)}>Price +</Button>
      <Button aria-label="Show more prices" onClick={() => zoomBy(1, 1.4)}>Price −</Button>
      {live ? <Button onClick={pause}>{replay ? "Hold picture" : "Pause"}</Button> : <Button variant="primary" onClick={goLive}>{replay ? "Back to the replay" : "Back to live"}</Button>}
      <Button disabled={shown === null} onClick={onSave}>Save picture</Button>
    </div>
  );
}
