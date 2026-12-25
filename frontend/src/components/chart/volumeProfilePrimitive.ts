import type {
  IChartApi, ISeriesApi, ISeriesPrimitive, ISeriesPrimitivePaneRenderer, ISeriesPrimitivePaneView, SeriesAttachedParameter,
  SeriesPrimitivePaneViewZOrder, SeriesType, Time,
} from "lightweight-charts";
import { volumeProfile, type ProfileBar, type VolumeProfile } from "../../lib/volumeProfile";

export interface ProfileColours {
  row: string;
  value: string;
  poc: string;
}

/** Share of the pane's width the longest row may take. */
const MAX_WIDTH_SHARE = 0.28;

/**
 * Draws the volume profile of the bars on screen at the right of the price pane, under the candles. The chart
 * calls the renderer on every repaint, so the profile follows scrolling, zooming and the price scale by itself.
 */
export class VolumeProfilePrimitive implements ISeriesPrimitive<Time> {
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private requestUpdate: (() => void) | null = null;
  private bars: readonly ProfileBar[] = [];
  private given: VolumeProfile | null = null;
  private colours: ProfileColours;
  private readonly views: ISeriesPrimitivePaneView[];

  constructor(colours: ProfileColours) {
    this.colours = colours;
    const renderer: ISeriesPrimitivePaneRenderer = {
      draw: () => undefined,
      drawBackground: (target) => {
        const profile = this.visibleProfile();
        const series = this.series;
        if (profile === null || series === null) return;
        target.useMediaCoordinateSpace(({ context, mediaSize }) => {
          const longest = profile.rows[profile.poc].volume;
          if (longest <= 0) return;
          context.save();
          profile.rows.forEach((row, i) => {
            const top = series.priceToCoordinate(row.high);
            const bottom = series.priceToCoordinate(row.low);
            if (top === null || bottom === null || row.volume <= 0) return;
            const y = Math.min(top, bottom);
            const height = Math.max(1, Math.abs(bottom - top) - 1);
            const width = Math.max(1, (row.volume / longest) * mediaSize.width * MAX_WIDTH_SHARE);
            const inValue = i >= profile.valueLow && i <= profile.valueHigh;
            context.globalAlpha = i === profile.poc ? 0.55 : inValue ? 0.3 : 0.14;
            context.fillStyle = i === profile.poc ? this.colours.poc : inValue ? this.colours.value : this.colours.row;
            context.fillRect(mediaSize.width - width, y, width, height);
          });
          context.restore();
        });
      },
    };
    const zOrder: SeriesPrimitivePaneViewZOrder = "bottom";
    this.views = [{ renderer: () => renderer, zOrder: () => zOrder }];
  }

  attached({ chart, series, requestUpdate }: SeriesAttachedParameter<Time>): void {
    this.chart = chart;
    this.series = series;
    this.requestUpdate = requestUpdate;
  }

  detached(): void {
    this.chart = null;
    this.series = null;
    this.requestUpdate = null;
  }

  paneViews(): readonly ISeriesPrimitivePaneView[] {
    return this.views;
  }

  /** The bars of the price series, oldest first; index i is logical index i on the time scale. */
  setBars(bars: readonly ProfileBar[]): void {
    this.bars = bars;
    this.requestUpdate?.();
  }

  /** A profile counted from real trades, instead of the estimate from the bars on screen. */
  setProfile(profile: VolumeProfile | null): void {
    this.given = profile;
    this.requestUpdate?.();
  }

  setColours(colours: ProfileColours): void {
    this.colours = colours;
    this.requestUpdate?.();
  }

  /** The profile of the bars now on screen, or null when none are. */
  visibleProfile(): VolumeProfile | null {
    if (this.given !== null) return this.given;
    const range = this.chart?.timeScale().getVisibleLogicalRange() ?? null;
    if (range === null || this.bars.length === 0) return null;
    const from = Math.max(0, Math.ceil(range.from));
    const to = Math.min(this.bars.length - 1, Math.floor(range.to));
    return to < from ? null : volumeProfile(this.bars.slice(from, to + 1));
  }
}
