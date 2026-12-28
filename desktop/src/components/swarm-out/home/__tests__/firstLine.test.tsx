/**
 * FirstLine — its words for every mix of counts. Questions: does the first thing it says follow
 * waits > runs > Swarm has it > stopped > nothing, does it say no fact twice, and is a count of
 * one read as one?
 */
import { beforeAll, describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import i18n from '../../../../i18n';
import { FirstLine } from '../FirstLine';
import type { HomeCounts } from '../homeModel';
import { fleet, machine } from './homeRuns';

const NO_COUNTS: HomeCounts = { waiting: 0, running: 0, onHive: 0, inChats: 0, review: 0, swarm: 0, stopped: 0, others: 0 };

beforeAll(async () => { await i18n.changeLanguage('en'); });

const said = (counts: Partial<HomeCounts>, known = true, stale = false) => {
  const { unmount } = render(<FirstLine counts={{ ...NO_COUNTS, ...counts }} known={known} failed={stale} stale={stale} fleet={null} guided={false} onChats={() => {}} />);
  const title = screen.getByRole('heading').textContent;
  const parts = [...document.querySelectorAll('.sh-parts > span')].map((e) => e.textContent);
  unmount();
  return [title, ...parts];
};

describe('FirstLine', () => {
  it('says what matters most first, and each fact once', () => {
    expect(said({ waiting: 1, running: 2, onHive: 1, inChats: 1, review: 1 })).toEqual(['1 waits for you', '2 others are running', '1 in your chats', '1 done, Swarm reviews and merges it']);
    expect(said({ running: 1, onHive: 1, others: 3 })).toEqual(['1 running, nothing for you to do', '1 on a Hive', '3 wait for others']);
    expect(said({ review: 2, swarm: 1 })).toEqual(['3 with Swarm, nothing for you to do', '2 done, Swarm reviews and merges them', '1 Swarm sees to']);
    expect(said({ stopped: 1 })).toEqual(['1 stopped']);
    expect(said({ running: 1, onHive: 1, stopped: 1 })).toEqual(['1 running, nothing for you to do', '1 on a Hive', '1 stopped']);
    expect(said({})[0]).toBe('Nothing is running');
  });

  it('counts as able to take work only what a task can go to: a stopped EC2 Hive, not a stopped SSH machine', () => {
    const at = (...hives: Parameters<typeof fleet>) => {
      const { unmount } = render(<FirstLine counts={NO_COUNTS} known failed={false} fleet={fleet(...hives)} guided={false} onChats={() => {}} />);
      const text = document.querySelector('.sh-parts')!.textContent; unmount(); return text;
    };
    const off = { status: 'stopped', reachable: null };
    expect(at(machine('a'), machine('b', off), machine('c', { ...off, carrier: 'ssh' }), machine('d', { status: 'pending', reachable: null }))).toContain('2 machines can take work');
    expect(at(machine('c', { ...off, carrier: 'ssh' }))).not.toContain('can take work');
  });

  it('a number that is only as last read says so, a stopped one too', () => {
    const last = 'as last read, reading again failed';
    expect(said({ review: 2 }, false, true)).toEqual(["Can't read what runs now", '2 done, Swarm reviews and merges them', last]);
    expect(said({ stopped: 1 }, false, true)).toEqual(["Can't read what runs now", '1 stopped', last]);
    expect(said({ others: 1 }, false, true)).toEqual(["Can't read what runs now", '1 waits for others', last]);
    expect(said({}, false, true)).toEqual(["Can't read what runs now"]);
  });

  it('while something is still being read it says so beside the numbers, and promises nothing', () => {
    expect(said({ running: 1, onHive: 1 }, false)).toEqual(['1 running', '1 on a Hive', 'the rest is still being read']);
    expect(said({ stopped: 1 }, false)[0]).toBe('Reading what runs…');
  });
});
