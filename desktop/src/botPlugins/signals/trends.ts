/** trends: the day's picks and what is rising, as External Signals' own route answers them
 *  (`/api/inbox/trends/summary`; the shapes are those of its schemas.py in the backend).
 *
 * @exports trendsService, trendsQuery, type TrendPoint, TrendSource, RisingItem, TrendSummaryOut
 */
import { asks, OVERLAY_STALE_MS } from '../../components/layout/overlayQueries';
import api from '../../services/api';

/** One feed entry a pick cites. */
export interface TrendSource {
  title: string;
  source_label: string;
  item_id: string | null;
  url: string;
  less?: boolean;
}

/** One pick: what is moving. `source_label`, `item_id` and `url` are its first source's. */
export interface TrendPoint {
  title: string;
  why: string;
  source_label: string;
  item_id: string | null;
  url: string;
  sources: TrendSource[];
  /** The person asked for less like it: like each of its sources. */
  less?: boolean;
}

type HeatUnit = 'points' | 'stars_per_day' | 'stars_today' | 'trending' | 'upvotes';

/** A repository or a model of the page's lists. */
export interface RisingItem {
  title: string;
  description: string;
  url: string;
  /** How hot it is where it was found; comparable inside one unit only. */
  heat: { value: number; unit: HeatUnit } | null;
}

export interface TrendSummaryOut {
  generated_at: string | null;
  points: TrendPoint[];
  feeds: number;
  /** YYYY-MM-DD, the local day of `points`; '' when there is none. */
  day: string;
  /** How many entries the feeds brought in the last 24 hours. */
  read_from: number;
  /** The days before, newest first. */
  earlier: Array<{ day: string; points: TrendPoint[] }>;
  /** The last 7 days, hottest first. */
  repositories: RisingItem[];
  models: RisingItem[];
}

const list = <T,>(raw: unknown): T[] => (Array.isArray(raw) ? (raw as T[]) : []);
const picks = (raw: unknown): TrendPoint[] => list<TrendPoint>(raw).map((p) => ({ ...p, sources: list<TrendSource>(p.sources) }));

export const trendsService = {
  async summary(): Promise<TrendSummaryOut> {
    const d = (await api.get('/inbox/trends/summary')).data as Partial<TrendSummaryOut> | undefined;
    return {
      generated_at: typeof d?.generated_at === 'string' ? d.generated_at : null,
      points: picks(d?.points),
      feeds: typeof d?.feeds === 'number' ? d.feeds : 0,
      day: typeof d?.day === 'string' ? d.day : '',
      read_from: typeof d?.read_from === 'number' ? d.read_from : 0,
      earlier: list<{ day: string; points: TrendPoint[] }>(d?.earlier).map((e) => ({ ...e, points: picks(e.points) })),
      repositories: list<RisingItem>(d?.repositories),
      models: list<RisingItem>(d?.models),
    };
  },
};

export const trendsQuery = () => ({
  queryKey: ['overlay', 'messages', 'trends'] as const,
  queryFn: asks(() => trendsService.summary()),
  staleTime: OVERLAY_STALE_MS,
  retry: false,
});
