import { describe, expect, test } from 'vite-plus/test';
import {
  adminPlayerHref,
  buildAppearanceSegments,
  segmentsToPercents,
  updateSearchParams,
  viewerPlayerHref,
} from './segments';

describe('buildAppearanceSegments', () => {
  test('returns empty array for empty or undefined input', () => {
    expect(buildAppearanceSegments(undefined)).toEqual([]);
    expect(buildAppearanceSegments([])).toEqual([]);
    expect(buildAppearanceSegments([{ timestamp: Number.NaN, match_score: 0.5 }])).toEqual([]);
  });

  test('merges points within 1.0s gap and splits past it', () => {
    const segments = buildAppearanceSegments(
      [
        { timestamp: 10.0, match_score: 0.42, frame_number: 100, detection_index: 0 },
        { timestamp: 10.8, match_score: 0.51, frame_number: 108, detection_index: 1 },
        { timestamp: 11.8, match_score: 0.44, frame_number: 118, detection_index: 2 },
        { timestamp: 12.9, match_score: 0.48, frame_number: 129, detection_index: 0 },
      ],
      1.0,
    );

    expect(segments).toEqual([
      {
        start: 10.0,
        end: 11.8,
        count: 3,
        maxScore: 0.51,
        decided: false,
        firstFrameNumber: 100,
        firstDetectionIndex: 0,
      },
      {
        start: 12.9,
        end: 12.9,
        count: 1,
        maxScore: 0.48,
        decided: false,
        firstFrameNumber: 129,
        firstDetectionIndex: 0,
      },
    ]);
  });

  test('marks flag-only segments as decided with null maxScore', () => {
    const segments = buildAppearanceSegments([
      { timestamp: 5.0, match_score: null, match_source: 'flag' },
      { timestamp: 5.5, match_score: null, match_source: 'flag' },
      { timestamp: 8.0, match_score: null, match_source: 'flag' },
      { timestamp: 8.4, match_score: 0.46 },
    ]);

    expect(segments).toHaveLength(2);
    expect(segments[0]).toMatchObject({
      start: 5.0,
      end: 5.5,
      count: 2,
      maxScore: null,
      decided: true,
    });
    expect(segments[1]).toMatchObject({
      start: 8.0,
      end: 8.4,
      count: 2,
      maxScore: 0.46,
      decided: false,
    });
  });

  test('sorts unsorted timestamps before segmenting', () => {
    const segments = buildAppearanceSegments([
      { timestamp: 20.4, match_score: 0.5 },
      { timestamp: 2.0, match_score: 0.42 },
      { timestamp: 20.0, match_score: 0.45 },
      { timestamp: 2.5, match_score: 0.47 },
    ]);

    expect(segments.map((s) => [s.start, s.end, s.count, s.maxScore])).toEqual([
      [2.0, 2.5, 2, 0.47],
      [20.0, 20.4, 2, 0.5],
    ]);
  });
});

describe('segmentsToPercents', () => {
  test('returns empty array when duration is missing or invalid', () => {
    const segs = [{ start: 10, end: 12 }];
    expect(segmentsToPercents(segs, undefined)).toEqual([]);
    expect(segmentsToPercents(segs, 0)).toEqual([]);
    expect(segmentsToPercents(segs, -10)).toEqual([]);
    expect(segmentsToPercents(segs, Number.NaN)).toEqual([]);
  });

  test('enforces min width and clamps positions within 0..100', () => {
    const result = segmentsToPercents(
      [
        { start: -5, end: -4 },
        { start: 50, end: 50.1 },
        { start: 99.6, end: 105 },
        { start: 20, end: 40 },
      ],
      100,
      0.8,
    );

    expect(result[0]).toEqual({ left: 0, width: 1, start: -5, end: -4 });
    expect(result[1]).toEqual({ left: 50, width: 0.8, start: 50, end: 50.1 });
    expect(result[2].left).toBeCloseTo(99.6, 5);
    expect(result[2].width).toBeCloseTo(0.4, 5);
    expect(result[3]).toEqual({ left: 20, width: 20, start: 20, end: 40 });
  });
});

describe('viewerPlayerHref', () => {
  test('encodes CJK video IDs and includes optional t and pin', () => {
    const videoId = '1-《全民造星IV》主題曲';
    const href = viewerPlayerHref({ videoId, timestamp: 12.34, pinContestantId: '23' });
    const parsed = new URL(href, 'https://mv.herballemon.dev');

    expect(parsed.pathname).toBe('/player');
    expect(parsed.searchParams.get('video')).toBe(videoId);
    expect(parsed.searchParams.get('t')).toBe('12.3');
    expect(parsed.searchParams.get('pin')).toBe('23');
    expect(href).toContain(encodeURIComponent(videoId));
  });

  test('omits t when absent/invalid and omits pin when null/empty', () => {
    expect(viewerPlayerHref({ videoId: 'reel-1' })).toBe('/player?video=reel-1');
    expect(viewerPlayerHref({ videoId: 'reel-1', timestamp: -2, pinContestantId: '' })).toBe(
      '/player?video=reel-1',
    );
    expect(viewerPlayerHref({ videoId: 'reel-1', timestamp: 0, pinContestantId: null })).toBe(
      '/player?video=reel-1&t=0',
    );
  });
});

describe('adminPlayerHref', () => {
  test('encodes CJK video IDs and formats finite non-negative timestamps', () => {
    const videoId = '1-《全民造星IV》主題曲';
    const href = adminPlayerHref({ videoId, timestamp: 51.24 });
    const parsed = new URL(href, 'https://mv.herballemon.dev/admin');

    expect(parsed.pathname).toBe('/player');
    expect(parsed.searchParams.get('video')).toBe(videoId);
    expect(parsed.searchParams.get('t')).toBe('51.2');
    expect(href).toContain(encodeURIComponent(videoId));
    expect(adminPlayerHref({ videoId: 'reel-1', timestamp: 0 })).toBe('/player?video=reel-1&t=0');
  });

  test('omits t when absent, null, or negative', () => {
    expect(adminPlayerHref({ videoId: 'reel-1' })).toBe('/player?video=reel-1');
    expect(adminPlayerHref({ videoId: 'reel-1', timestamp: null })).toBe('/player?video=reel-1');
    expect(adminPlayerHref({ videoId: 'reel-1', timestamp: -1 })).toBe('/player?video=reel-1');
  });
});

describe('updateSearchParams', () => {
  test('clones params, sets non-empty values, and deletes nullish/empty keys', () => {
    const current = new URLSearchParams('video=reel-1&t=12&dossier=5&pin=9');
    const next = updateSearchParams(current, {
      t: '30',
      dossier: null,
      pin: '',
      extra: undefined,
      view: 'grid',
    });

    expect(current.toString()).toBe('video=reel-1&t=12&dossier=5&pin=9');
    expect(next.get('video')).toBe('reel-1');
    expect(next.get('t')).toBe('30');
    expect(next.get('view')).toBe('grid');
    expect(next.has('dossier')).toBe(false);
    expect(next.has('pin')).toBe(false);
    expect(next.has('extra')).toBe(false);
  });
});
