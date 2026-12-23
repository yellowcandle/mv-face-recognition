import { describe, expect, test } from 'vite-plus/test';
import { aggregateContestantAppearances } from './useContestantAppearances';
import type { RawRecognitionResult } from './useContestantAppearances';

const SAMPLE_RESULTS: RawRecognitionResult[] = [
  { video_id: '10-reel', timestamp: 30, match_score: 0.42 },
  { video_id: '2-reel', timestamp: 5.0, match_score: 0.5 },
  { video_id: '2-reel', timestamp: 5.6, match_score: 0.6 },
  { video_id: '2-reel', timestamp: 12.0, match_score: null, match_source: 'flag' },
  { video_id: 'test-video-mv2', timestamp: 1.0, match_score: 0.99 },
  { video_id: '3-flag-only', timestamp: 4.0, match_score: null, match_source: 'flag' },
  { video_id: '3-flag-only', timestamp: 4.5, match_score: null, match_source: 'flag' },
];

describe('aggregateContestantAppearances', () => {
  test('filters test-* clips by default and sorts reels numerically', () => {
    const names = new Map([
      ['2-reel', '2-《全民造星IV》主題曲 《前傳》MV 2021夏の次部曲：試煉'],
      ['3-flag-only', '3-《全民造星IV》主題曲 《前傳》MV 2021夏の三部曲：終章'],
      ['10-reel', '10-《全民造星IV》主題曲'],
    ]);

    const summary = aggregateContestantAppearances('12', SAMPLE_RESULTS, {
      videoNamesById: names,
    });

    expect(summary.contestantId).toBe('12');
    expect(summary.reelsCount).toBe(3);
    expect(summary.totalAppearances).toBe(6);
    expect(summary.reels.map((r) => r.videoId)).toEqual(['2-reel', '3-flag-only', '10-reel']);

    expect(summary.avgScore).toBeCloseTo((0.5 + 0.6 + 0.42) / 3, 5);
    expect(summary.maxScore).toBe(0.6);

    const reel2 = summary.reels[0];
    expect(reel2.shortName).toBe('次部曲');
    expect(reel2.heading).toBe('第 2 卷 · 次部曲 · 試煉');
    expect(reel2.totalAppearances).toBe(3);
    expect(reel2.firstTimestamp).toBe(5.0);
    expect(reel2.lastTimestamp).toBe(12.0);
    expect(reel2.avgScore).toBeCloseTo(0.55, 5);
    expect(reel2.maxScore).toBe(0.6);
    expect(reel2.decided).toBe(false);
    expect(reel2.segments).toHaveLength(2);

    const reel3 = summary.reels[1];
    expect(reel3.avgScore).toBeNull();
    expect(reel3.maxScore).toBeNull();
    expect(reel3.decided).toBe(true);
    expect(reel3.segments).toHaveLength(1);
    expect(reel3.segments[0].decided).toBe(true);
  });

  test('includes test-* clips when includeTests is true', () => {
    const summary = aggregateContestantAppearances('12', SAMPLE_RESULTS, {
      includeTests: true,
    });

    expect(summary.reelsCount).toBe(4);
    expect(summary.totalAppearances).toBe(7);
    expect(summary.reels.some((r) => r.videoId === 'test-video-mv2')).toBe(true);
    expect(summary.maxScore).toBe(0.99);
    expect(summary.avgScore).toBeCloseTo((0.5 + 0.6 + 0.42 + 0.99) / 4, 5);
  });

  test('returns zeroed summary when all records are filtered out', () => {
    const summary = aggregateContestantAppearances('99', [
      { video_id: 'test-only', timestamp: 2, match_score: 0.7 },
    ]);

    expect(summary).toEqual({
      contestantId: '99',
      totalAppearances: 0,
      reelsCount: 0,
      avgScore: null,
      maxScore: null,
      reels: [],
    });
  });
});
