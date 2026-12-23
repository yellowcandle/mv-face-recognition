export interface AppearancePoint {
  timestamp: number;
  frame_number?: number;
  match_score: number | null;
  match_source?: 'flag' | 'frame' | 'track' | null;
  bbox?: [number, number, number, number] | number[];
  detection_index?: number;
}

export interface AppearanceSegment {
  start: number;
  end: number;
  count: number;
  maxScore: number | null;
  decided: boolean;
  firstFrameNumber?: number;
  firstDetectionIndex?: number;
}

/**
 * Group appearance timestamps into contiguous segments whenever consecutive points
 * sit within `gapSec` seconds of each other.
 */
export function buildAppearanceSegments(
  appearances: readonly AppearancePoint[] | undefined,
  gapSec = 1.0,
): AppearanceSegment[] {
  if (!appearances || appearances.length === 0) return [];
  const valid = appearances
    .filter((p) => Number.isFinite(p.timestamp))
    .slice()
    .sort((a, b) => a.timestamp - b.timestamp);
  if (valid.length === 0) return [];

  const segments: AppearanceSegment[] = [];
  for (const point of valid) {
    const score =
      typeof point.match_score === 'number' && Number.isFinite(point.match_score)
        ? point.match_score
        : null;
    const isFlag = point.match_source === 'flag';
    const current = segments[segments.length - 1];

    if (!current || point.timestamp - current.end > gapSec) {
      segments.push({
        start: point.timestamp,
        end: point.timestamp,
        count: 1,
        maxScore: score,
        decided: score === null && isFlag,
        ...(point.frame_number !== undefined ? { firstFrameNumber: point.frame_number } : {}),
        ...(point.detection_index !== undefined
          ? { firstDetectionIndex: point.detection_index }
          : {}),
      });
    } else {
      current.end = point.timestamp;
      current.count += 1;
      if (score !== null) {
        current.maxScore = current.maxScore === null ? score : Math.max(current.maxScore, score);
        current.decided = false;
      } else if (isFlag && current.maxScore === null) {
        current.decided = true;
      }
    }
  }

  return segments;
}

/**
 * Convert appearance segments into clamped percentage bars along a reel's duration.
 */
export function segmentsToPercents(
  segments: readonly Pick<AppearanceSegment, 'start' | 'end'>[],
  duration: number | undefined,
  minWidthPct = 0.8,
): Array<{ left: number; width: number; start: number; end: number }> {
  if (!duration || !Number.isFinite(duration) || duration <= 0) return [];
  return segments.map((seg) => {
    const rawLeft = (seg.start / duration) * 100;
    const left = Math.max(0, Math.min(100, rawLeft));
    const spanPct = ((seg.end - seg.start) / duration) * 100;
    const width = Math.min(100 - left, Math.max(spanPct, minWidthPct));
    return { left, width, start: seg.start, end: seg.end };
  });
}

/** Build a deep link into the viewer screening room. */
export function viewerPlayerHref(opts: {
  videoId: string;
  timestamp?: number | null;
  pinContestantId?: string | null;
}): string {
  const params = new URLSearchParams();
  params.set('video', opts.videoId);
  if (
    typeof opts.timestamp === 'number' &&
    Number.isFinite(opts.timestamp) &&
    opts.timestamp >= 0
  ) {
    params.set('t', String(Number(opts.timestamp.toFixed(1))));
  }
  if (opts.pinContestantId) {
    params.set('pin', opts.pinContestantId);
  }
  return `/player?${params.toString()}`;
}

/**
 * Build a router-relative deep link into the Admin player (`/player?video=...&t=...`).
 * Note: `apps/admin` mounts `<BrowserRouter basename="/admin">`, so `<Link to={...}>`
 * expects `/player?...` without the `/admin` prefix.
 */
export function adminPlayerHref(opts: { videoId: string; timestamp?: number | null }): string {
  const params = new URLSearchParams();
  params.set('video', opts.videoId);
  if (
    typeof opts.timestamp === 'number' &&
    Number.isFinite(opts.timestamp) &&
    opts.timestamp >= 0
  ) {
    params.set('t', String(Number(opts.timestamp.toFixed(1))));
  }
  return `/player?${params.toString()}`;
}

/** Return a cloned URLSearchParams with non-empty values set and nullish/empty keys removed. */
export function updateSearchParams(
  current: URLSearchParams,
  updates: Record<string, string | null | undefined>,
): URLSearchParams {
  const next = new URLSearchParams(current);
  for (const [key, value] of Object.entries(updates)) {
    if (value == null || value === '') {
      next.delete(key);
    } else {
      next.set(key, value);
    }
  }
  return next;
}
