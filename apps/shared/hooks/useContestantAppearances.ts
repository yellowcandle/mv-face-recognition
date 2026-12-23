import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { assertOk } from '../lib/adminApi';
import { videoShortName } from '../lib/format';
import { isTestClip, reelHeading } from '../lib/reels';
import { buildAppearanceSegments } from '../lib/segments';
import type { AppearanceSegment } from '../lib/segments';
import { useVideos } from './useVideos';

export interface RawRecognitionResult {
  video_id: string;
  timestamp: number;
  match_score: number | null;
  match_source?: 'flag';
  frame_number?: number;
  bbox?: number[];
  detection_index?: number;
}

export interface ContestantReelAppearances {
  videoId: string;
  shortName: string;
  heading: string;
  totalAppearances: number;
  firstTimestamp: number;
  lastTimestamp: number;
  avgScore: number | null;
  maxScore: number | null;
  decided: boolean;
  segments: AppearanceSegment[];
}

export interface ContestantAppearancesSummary {
  contestantId: string;
  totalAppearances: number;
  reelsCount: number;
  avgScore: number | null;
  maxScore: number | null;
  reels: ContestantReelAppearances[];
}

function isFiniteScore(value: number | null | undefined): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

/**
 * Group a contestant's raw recognition records by reel, filtering out `test-*`
 * fixture clips unless `options.includeTests` is true.
 */
export function aggregateContestantAppearances(
  contestantId: string,
  results: readonly RawRecognitionResult[],
  options?: { includeTests?: boolean; videoNamesById?: ReadonlyMap<string, string> },
): ContestantAppearancesSummary {
  const includeTests = Boolean(options?.includeTests);
  const grouped = new Map<string, RawRecognitionResult[]>();

  for (const r of results) {
    if (!includeTests && isTestClip(r.video_id)) continue;
    if (!Number.isFinite(r.timestamp)) continue;
    const list = grouped.get(r.video_id);
    if (list) list.push(r);
    else grouped.set(r.video_id, [r]);
  }

  const sortedVideoIds = Array.from(grouped.keys()).sort((a, b) =>
    a.localeCompare(b, 'zh-Hant', { numeric: true }),
  );

  let totalAppearances = 0;
  let allScoreSum = 0;
  let allScoreCount = 0;
  let allMaxScore: number | null = null;

  const reels: ContestantReelAppearances[] = sortedVideoIds.map((videoId) => {
    const points = grouped
      .get(videoId)!
      .slice()
      .sort((a, b) => a.timestamp - b.timestamp);
    const segments = buildAppearanceSegments(points, 1.0);

    let scoreSum = 0;
    let scoreCount = 0;
    let maxScore: number | null = null;
    let hasFlag = false;

    for (const p of points) {
      if (isFiniteScore(p.match_score)) {
        scoreSum += p.match_score;
        scoreCount += 1;
        maxScore = maxScore === null ? p.match_score : Math.max(maxScore, p.match_score);
      }
      if (p.match_source === 'flag') hasFlag = true;
    }

    totalAppearances += points.length;
    allScoreSum += scoreSum;
    allScoreCount += scoreCount;
    if (maxScore !== null) {
      allMaxScore = allMaxScore === null ? maxScore : Math.max(allMaxScore, maxScore);
    }

    const nameOrId = options?.videoNamesById?.get(videoId) ?? videoId;

    return {
      videoId,
      shortName: videoShortName(nameOrId),
      heading: reelHeading(nameOrId),
      totalAppearances: points.length,
      firstTimestamp: points[0].timestamp,
      lastTimestamp: points[points.length - 1].timestamp,
      avgScore: scoreCount > 0 ? scoreSum / scoreCount : null,
      maxScore,
      decided: maxScore === null && hasFlag,
      segments,
    };
  });

  return {
    contestantId,
    totalAppearances,
    reelsCount: reels.length,
    avgScore: allScoreCount > 0 ? allScoreSum / allScoreCount : null,
    maxScore: allMaxScore,
    reels,
  };
}

export function useContestantAppearances(
  contestantId: string | null,
  options?: { includeTests?: boolean },
): {
  data: ContestantAppearancesSummary | undefined;
  isLoading: boolean;
  isError: boolean;
  error: unknown;
  refetch: () => void;
} {
  const includeTests = Boolean(options?.includeTests);
  const { data: videos = [] } = useVideos('', { includeTests });

  const query = useQuery<RawRecognitionResult[]>({
    queryKey: ['contestant-appearances', contestantId, includeTests],
    enabled: Boolean(contestantId),
    staleTime: 5 * 60 * 1000,
    queryFn: async ({ signal }) => {
      const res = await fetch(
        `/api/recognition/results?contestant_id=${encodeURIComponent(contestantId!)}`,
        { signal },
      );
      await assertOk(res);
      const json = await res.json();
      if (Array.isArray(json)) return json as RawRecognitionResult[];
      if (json && Array.isArray(json.results)) return json.results as RawRecognitionResult[];
      return [];
    },
  });

  const data = useMemo(() => {
    if (!contestantId || !query.data) return undefined;
    const videoNamesById = new Map(videos.map((v) => [v.id, v.name]));
    return aggregateContestantAppearances(contestantId, query.data, {
      includeTests,
      videoNamesById,
    });
  }, [contestantId, query.data, videos, includeTests]);

  return {
    data,
    isLoading: query.isLoading,
    isError: query.isError,
    error: query.error,
    refetch: () => {
      void query.refetch();
    },
  };
}
