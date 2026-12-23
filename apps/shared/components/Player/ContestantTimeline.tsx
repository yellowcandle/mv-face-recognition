import React, { useMemo, useCallback, useEffect, useRef, useState } from 'react';
import { BAND_STAMP, bandFor, detectionWord } from '../../lib/bands';
import { formatMmSs } from '../../lib/format';
import { buildAppearanceSegments, segmentsToPercents } from '../../lib/segments';
import type { AppearanceSegment } from '../../lib/segments';

interface Appearance {
  timestamp: number;
  frame_number: number;
  match_score: number | null; // raw cosine; null when an accepted flag named this appearance
  match_source?: 'flag' | 'frame' | 'track' | null;
  bbox: [number, number, number, number]; // frame fractions, canonical [x1, y1, x2, y2]
}

interface ContestantData {
  appearances: Appearance[];
  total_appearances: number;
  average_match_score: number | null; // raw cosine; null when only flags named this contestant
  first_appearance: number;
  last_appearance: number;
  contestant_info: { id: string; name: string; nickname: string };
}

export interface ContestantTimelineProps {
  contestantTimeline: Record<string, ContestantData>;
  duration: number;
  currentTime: number;
  onSeek: (time: number) => void;
  activeContestantId?: string | null;
  onSelectContestant?: (contestantId: string) => void;
}

interface TimelineEntry {
  key: string;
  data: ContestantData;
  segments: AppearanceSegment[];
}

interface TimelineRowProps {
  entry: TimelineEntry;
  duration: number;
  isActive: boolean;
  /** Live rounded playback time only while this row holds keyboard focus. */
  focusedTimeSec: number | null;
  currentTimeRef: React.RefObject<number>;
  onFocusChange: (key: string | null) => void;
  onSeek: (time: number) => void;
  onSelectContestant?: (contestantId: string) => void;
}

const TimelineRow = React.memo(function TimelineRow({
  entry,
  duration,
  isActive,
  focusedTimeSec,
  currentTimeRef,
  onFocusChange,
  onSeek,
  onSelectContestant,
}: TimelineRowProps) {
  const nickname = entry.data.contestant_info.nickname || entry.data.contestant_info.name;
  const titleText =
    entry.data.average_match_score == null
      ? `${nickname} · ${detectionWord({ match_source: 'flag', match_score: null })}`
      : `${nickname} · 平均 ${entry.data.average_match_score.toFixed(2)} ${BAND_STAMP[bandFor(entry.data.average_match_score)].word}`;

  const segmentBars = useMemo(
    () => segmentsToPercents(entry.segments, duration, 0.3),
    [entry.segments, duration],
  );

  const handleBarClick = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      if (duration <= 0) return;
      const rect = e.currentTarget.getBoundingClientRect();
      if (rect.width <= 0) return;
      const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      onSeek(ratio * duration);
    },
    [duration, onSeek],
  );

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      if (duration <= 0) return;
      const now = currentTimeRef.current ?? 0;
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault();
        onSeek(Math.max(0, Math.min(duration, now + (e.key === 'ArrowRight' ? 5 : -5))));
      } else if (e.key === 'Home') {
        e.preventDefault();
        onSeek(entry.segments[0]?.start ?? 0);
      } else if (e.key === 'End') {
        e.preventDefault();
        onSeek(entry.segments[entry.segments.length - 1]?.start ?? duration);
      } else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        const next = entry.segments.find((seg) => seg.start > now + 0.2) ?? entry.segments[0];
        if (next) onSeek(next.start);
      }
    },
    [duration, currentTimeRef, onSeek, entry.segments],
  );

  return (
    <div
      className={`flex h-9 items-center gap-2 border-b border-carbon-deep/13 px-1 transition-colors ${
        isActive ? 'bg-stamp/6' : ''
      }`}
    >
      {onSelectContestant ? (
        <button
          type="button"
          onClick={() => onSelectContestant(entry.key)}
          aria-pressed={isActive}
          title={titleText}
          className={`w-16 shrink-0 cursor-pointer truncate text-left font-kai text-[12px] transition-colors ${
            isActive ? 'font-bold text-stamp' : 'text-carbon-soft hover:text-carbon-deep'
          }`}
        >
          {nickname}
        </button>
      ) : (
        <div
          className={`w-16 shrink-0 truncate font-kai text-[12px] ${
            isActive ? 'font-bold text-stamp' : 'text-carbon-soft'
          }`}
          title={titleText}
        >
          {nickname}
        </div>
      )}

      <div
        role="slider"
        tabIndex={duration > 0 ? 0 : -1}
        aria-label={`${nickname} 時間軸，共 ${entry.data.total_appearances} 次出場`}
        aria-valuemin={0}
        aria-valuemax={Math.round(duration)}
        aria-valuenow={focusedTimeSec ?? Math.round(entry.segments[0]?.start ?? 0)}
        aria-valuetext={focusedTimeSec !== null ? formatMmSs(focusedTimeSec) : undefined}
        className="relative h-5 flex-1 cursor-pointer overflow-hidden rounded-xs bg-tint"
        onFocus={() => onFocusChange(entry.key)}
        onBlur={() => onFocusChange(null)}
        onClick={handleBarClick}
        onKeyDown={handleKeyDown}
      >
        {segmentBars.map((bar, i) => (
          <div
            key={i}
            className={`absolute top-0 h-full ${isActive ? 'bg-stamp' : 'bg-carbon-soft'}`}
            style={{ left: `${bar.left}%`, width: `${bar.width}%` }}
          />
        ))}

        <div
          className="pointer-events-none absolute top-0 z-10 h-full w-0.5 bg-stamp"
          style={{ left: 'var(--playhead-pct)' }}
        />
      </div>
    </div>
  );
});

export const ContestantTimeline = React.memo(function ContestantTimeline({
  contestantTimeline,
  duration,
  currentTime,
  onSeek,
  activeContestantId = null,
  onSelectContestant,
}: ContestantTimelineProps) {
  const [focusedKey, setFocusedKey] = useState<string | null>(null);
  const currentTimeRef = useRef(currentTime);
  useEffect(() => {
    currentTimeRef.current = currentTime;
  }, [currentTime]);

  const handleFocusChange = useCallback((key: string | null) => {
    setFocusedKey(key);
  }, []);

  const entries = useMemo<TimelineEntry[]>(() => {
    return Object.entries(contestantTimeline).map(([key, data]) => ({
      key,
      data,
      segments: buildAppearanceSegments(data.appearances, 1.0),
    }));
  }, [contestantTimeline]);

  const playheadPercent =
    duration > 0 ? Math.max(0, Math.min(100, (currentTime / duration) * 100)) : 0;
  const roundedTime = Math.round(currentTime);

  return (
    <div className="flex w-full flex-col gap-2">
      <h3 className="font-kai text-[18px] font-normal text-carbon-deep">參賽者時間軸</h3>

      <div
        className="max-h-[220px] overflow-y-auto"
        style={{ '--playhead-pct': `${playheadPercent}%` } as React.CSSProperties}
      >
        {entries.map((entry) => (
          <TimelineRow
            key={entry.key}
            entry={entry}
            duration={duration}
            isActive={activeContestantId != null && entry.key === activeContestantId}
            focusedTimeSec={focusedKey === entry.key ? roundedTime : null}
            currentTimeRef={currentTimeRef}
            onFocusChange={handleFocusChange}
            onSeek={onSeek}
            onSelectContestant={onSelectContestant}
          />
        ))}
      </div>
    </div>
  );
});
