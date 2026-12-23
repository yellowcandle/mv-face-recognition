import { useMemo } from 'react';
import { segmentsToPercents, type AppearanceSegment } from '../lib/segments';

export interface SegmentBarProps {
  segments: readonly Pick<AppearanceSegment, 'start' | 'end'>[];
  duration: number | undefined;
  minWidthPct?: number;
  className?: string;
  barClassName?: string;
}

/** Percentage-positioned appearance interval track shared across ledger, dossier, and MV rows. */
export function SegmentBar({
  segments,
  duration,
  minWidthPct = 0.8,
  className = '',
  barClassName = 'bg-carbon-deep',
}: SegmentBarProps) {
  const ticks = useMemo(
    () => segmentsToPercents(segments, duration, minWidthPct),
    [segments, duration, minWidthPct],
  );

  return (
    <span
      aria-hidden="true"
      className={`relative block overflow-hidden rounded-xs bg-tint ${className}`}
    >
      {ticks.map((tick, idx) => (
        <span
          key={`${tick.start}-${idx}`}
          className={`absolute top-0 h-full ${barClassName}`}
          style={{ left: `${tick.left}%`, width: `${tick.width}%` }}
        />
      ))}
    </span>
  );
}
