/**
 * OverlayHost: one page at a time over the chats (host rendered on its own, so its part of
 * the bar is a header above the content; the bar itself is ChatHeader's).
 *
 * - opens and closes with activeOverlay, a fresh content instance each time;
 * - its geometry reads no measured coordinate (the app's CSS zoom cannot shift it);
 * - Escape, focus, and Tab left to the browser (the left nav beside it stays usable);
 * - the place's tabs, the way back to a parent surface, a surface's breadcrumb and its own
 *   controls in the bar;
 * - a surface that throws shows its error in its own place.
 */
import { describe, it, expect, afterEach, vi } from 'vitest';
import { lazy, useContext, useEffect, useState } from 'react';
import { OverlayCrumbsContext, useOverlayCrumbs } from './overlayCrumbs';
import { render, screen, act, cleanup, fireEvent } from '@testing-library/react';
import { OverlayProvider, useOverlay } from '../../contexts/OverlayContext';
import { OverlayHost } from './OverlayHost';
import { registerOverlay } from './overlayRegistry';
import { PLACES } from './navTable';
import { pageBar } from './pageBar';
import { SurfaceTabs } from '../overlay';

// Test surfaces registered under REAL ids (this file does not import overlaySurfaces,
// so the registry holds only these): the host takes the place's name and tabs from
// navTable, as it does for every surface.
registerOverlay({
  id: 'todo',
  render: () => <div data-testid="test-surface-content">hello</div>,
});

function Harness() {
  const { openOverlay, closeOverlay } = useOverlay();
  return (
    <div>
      <button data-testid="open" onClick={() => openOverlay('todo')}>open</button>
      <button data-testid="close" onClick={() => closeOverlay()}>close</button>
      <OverlayHost />
    </div>
  );
}

function renderHost() {
  return render(<OverlayProvider><Harness /></OverlayProvider>);
}

afterEach(cleanup);

describe('OverlayHost — mount/unmount driven by activeOverlay', () => {
  it('renders nothing when no surface is active', () => {
    renderHost();
    expect(screen.queryByTestId('page-stage')).toBeNull();
  });

  it('renders the registered surface content when opened', () => {
    renderHost();
    act(() => screen.getByTestId('open').click());
    expect(screen.getByTestId('page-stage')).toBeInTheDocument();
    expect(screen.getByTestId('test-surface-content')).toBeInTheDocument();
    expect(screen.getByRole('heading').textContent).toBe('Needs You');   // its place (navTable)
    expect(screen.getByTestId('page-stage')).toHaveAttribute('data-page', 'todo');
  });
});

describe('OverlayHost — fresh mount per open (replaces NewBrain reset-on-reopen hack)', () => {
  // A surface that carries local state; the host must give it a FRESH instance each
  // open (unmount on close → remount on reopen), so no state leaks across opens.
  let mounts = 0;
  function StatefulProbe() {
    // useEffect([]) fires exactly ONCE per real mount — the honest remount probe
    // (a render-body counter would over-count React's re-renders).
    useEffect(() => { mounts += 1; }, []);
    return <div data-testid="stateful-content" />;
  }
  registerOverlay({ id: 'history', render: () => <StatefulProbe /> });

  it('mounts a FRESH surface instance on each open (state cannot leak across opens)', () => {
    mounts = 0;
    function H() {
      const { openOverlay, closeOverlay } = useOverlay();
      return (
        <div>
          <button data-testid="o" onClick={() => openOverlay('history')}>o</button>
          <button data-testid="c" onClick={() => closeOverlay()}>c</button>
          <OverlayHost />
        </div>
      );
    }
    render(<OverlayProvider><H /></OverlayProvider>);
    act(() => screen.getByTestId('o').click());
    expect(mounts).toBe(1);
    act(() => screen.getByTestId('c').click());
    act(() => screen.getByTestId('o').click());
    // A SECOND real mount → fresh instance, no leaked state (the #4b guarantee, now
    // structural via the host lifecycle rather than a per-surface reset hack).
    expect(mounts).toBe(2);
  });
});

describe('OverlayHost — the page and its tabs', () => {
  it('writes no measured geometry: the class alone places it (index.css .page-stage)', () => {
    renderHost();
    act(() => screen.getByTestId('open').click());
    const stage = screen.getByTestId('page-stage');
    expect(stage.className).toContain('page-stage');
    expect(stage.getAttribute('style')).toBeNull();
  });

  /** A place whose surfaces are tabs, whichever places of the app have them today. */
  const withTabs = () => { PLACES['needs-you'].tabs = ['needs-you', 'todo']; };
  afterEach(() => { delete PLACES['needs-you'].tabs; });

  it('the place\'s tabs switch the surface in place; the shown one is selected', () => {
    withTabs();
    registerOverlay({ id: 'needs-you', render: () => <div data-testid="decisions" /> });
    renderHost();
    act(() => screen.getByTestId('open').click());
    const tab = (id: string) => screen.getByTestId(`page-tab-${id}`);
    expect(tab('todo')).toHaveAttribute('aria-selected', 'true');
    act(() => tab('needs-you').click());
    expect(screen.getByTestId('decisions')).toBeInTheDocument();
    expect(screen.queryByTestId('test-surface-content')).toBeNull();
    expect(tab('needs-you')).toHaveAttribute('aria-selected', 'true');
    expect(tab('todo')).toHaveAttribute('aria-selected', 'false');
  });

  it('with a bar on screen its part is drawn there, and no second header appears', () => {
    withTabs();
    const bar = document.createElement('div');
    document.body.appendChild(bar);
    act(() => pageBar.ref(bar));
    renderHost();
    act(() => screen.getByTestId('open').click());
    expect(bar.querySelector('[data-testid="page-tab-todo"]')).not.toBeNull();
    expect(screen.queryByTestId('page-header')).toBeNull();
    act(() => pageBar.ref(null));
    expect(screen.getByTestId('page-header')).toBeInTheDocument();
    bar.remove();
  });

  it('a surface\'s own views are drawn at the bar\'s right end and keep their state in the surface', () => {
    function Viewed() {
      const [v, setV] = useState<'a' | 'b'>('a');
      return <><SurfaceTabs label="Views" value={v} onChange={setV} items={[{ key: 'a', label: 'First' }, { key: 'b', label: 'Second' }]} /><p>shown {v}</p></>;
    }
    registerOverlay({ id: 'context', render: () => <Viewed /> });
    function H() {
      const { openOverlay } = useOverlay();
      return <div><button data-testid="o" onClick={() => openOverlay('context')}>o</button><OverlayHost /></div>;
    }
    render(<OverlayProvider><H /></OverlayProvider>);
    act(() => screen.getByTestId('o').click());
    const second = screen.getByRole('tab', { name: 'Second' });
    expect(screen.getByTestId('page-slot').contains(second)).toBe(true);
    act(() => second.click());
    expect(screen.getByText('shown b')).toBeInTheDocument();
  });
});

describe('OverlayHost — closing while the content code is still loading', () => {
  it('unmounts at once even if the lazy content never resolved', () => {
    const Never = lazy(() => new Promise<{ default: () => null }>(() => {}));
    registerOverlay({ id: 'pollinate', render: () => <Never /> });
    function H() {
      const { openOverlay, closeOverlay } = useOverlay();
      return (
        <div>
          <button data-testid="o" onClick={() => openOverlay('pollinate')}>o</button>
          <button data-testid="c" onClick={() => closeOverlay()}>c</button>
          <OverlayHost />
        </div>
      );
    }
    render(<OverlayProvider><H /></OverlayProvider>);
    act(() => screen.getByTestId('o').click());
    expect(screen.getByTestId('page-loading')).toBeInTheDocument();
    act(() => screen.getByTestId('c').click());
    expect(screen.queryByTestId('page-stage')).toBeNull();
  });
});

describe('OverlayHost — a layer: Escape and focus (hooks/useLayer)', () => {
  // A surface with a rename field that takes Escape for itself, like the Workspace
  // explorer's, and a plain button.
  registerOverlay({
    id: 'library',
    render: () => (
      <div>
        <input data-testid="rename" onKeyDown={(e) => { if (e.key === 'Escape') e.preventDefault(); }} />
        <button data-testid="plain">plain</button>
      </div>
    ),
  });
  function LibraryHarness() {
    const { openOverlay, activeOverlay } = useOverlay();
    return (
      <div>
        <button data-testid="card" onClick={() => openOverlay('library')}>Library</button>
        <span data-testid="active">{activeOverlay ?? 'none'}</span>
        <OverlayHost />
      </div>
    );
  }
  const open = () => {
    render(<OverlayProvider><LibraryHarness /></OverlayProvider>);
    const card = screen.getByTestId('card');
    card.focus();
    act(() => card.click());
    return card;
  };

  it('Escape in a field that takes it for itself (a rename) does not close the overlay', () => {
    open();
    fireEvent.keyDown(screen.getByTestId('rename'), { key: 'Escape' });
    expect(screen.getByTestId('active').textContent).toBe('library');
  });

  it('an Escape nobody inside handled closes the overlay, and focus goes back to the card that opened it', () => {
    const card = open();
    const panel = screen.getByRole('region', { name: 'Brain' });
    expect(panel.contains(document.activeElement)).toBe(true);   // focus moved in
    fireEvent.keyDown(screen.getByTestId('plain'), { key: 'Escape' });
    expect(screen.getByTestId('active').textContent).toBe('none');
    expect(document.activeElement).toBe(card);
  });

  it('Tab is not trapped: the left nav beside the overlay stays reachable', () => {
    open();
    const plain = screen.getByTestId('plain');
    plain.focus();
    expect(fireEvent.keyDown(plain, { key: 'Tab' })).toBe(true);   // left to the browser
  });
});

describe('OverlayHost — the way back to a parent surface and to a surface home (navTable parent / tabGoesHome)', () => {
  registerOverlay({ id: 'new-brain', render: () => <div data-testid="new-brain-content" /> });
  registerOverlay({ id: 'brain-hub', render: () => <div data-testid="brain-hub-content" /> });
  function H() {
    const { openOverlay } = useOverlay();
    return (
      <div>
        <button data-testid="open-nb" onClick={() => openOverlay('new-brain')}>nb</button>
        <button data-testid="open-hub" onClick={() => openOverlay('brain-hub')}>hub</button>
        <OverlayHost />
      </div>
    );
  }

  it('New Brain shows the way back to All Brains instead of the tabs, and it opens All Brains', () => {
    render(<OverlayProvider><H /></OverlayProvider>);
    act(() => screen.getByTestId('open-nb').click());
    const parent = screen.getByTestId('page-parent');
    expect(parent.textContent).toContain('All Brains');
    expect(screen.queryByTestId('page-tabs')).toBeNull();
    act(() => parent.click());
    expect(screen.getByTestId('brain-hub-content')).toBeInTheDocument();
    expect(screen.queryByTestId('page-parent')).toBeNull();
  });

  it('the tab of the shown All Brains fires swarm:show-brain-hub with no target (it reads it as go home)', () => {
    render(<OverlayProvider><H /></OverlayProvider>);
    act(() => screen.getByTestId('open-hub').click());
    const seen: unknown[] = [];
    const on = (e: Event) => seen.push((e as CustomEvent).detail);
    window.addEventListener('swarm:show-brain-hub', on);
    act(() => screen.getByTestId('page-tab-brain-hub').click());
    window.removeEventListener('swarm:show-brain-hub', on);
    expect(seen).toHaveLength(1);
    expect((seen[0] as { brain?: string } | null)?.brain).toBeUndefined();
    expect(screen.getByTestId('brain-hub-content')).toBeInTheDocument();
  });
});


describe('OverlayHost — a surface’s breadcrumb (overlayCrumbs)', () => {
  function Crumbing() {
    const [page, setPage] = useState('Waiting on you');
    useOverlayCrumbs([{ label: 'Inbox Bot', onClick: () => setPage('Waiting on you'), testid: 'c-bot' },
      { label: page, testid: 'c-page' }]);
    return <button type="button" data-testid="go-report" onClick={() => setPage('Weekly report')}>r</button>;
  }
  registerOverlay({ id: 'bots', render: () => <Crumbing /> });
  function H() {
    const { openOverlay } = useOverlay();
    return (
      <div>
        <button data-testid="open-bots" onClick={() => openOverlay('bots')}>b</button>
        <button data-testid="open-todo" onClick={() => openOverlay('todo')}>t</button>
        <OverlayHost />
      </div>
    );
  }

  it('shows its crumbs after the name; follows the surface; another surface has none', () => {
    render(<OverlayProvider><H /></OverlayProvider>);
    act(() => screen.getByTestId('open-bots').click());
    expect(screen.getAllByTestId('page-crumb').map((c) => c.textContent)).toEqual(['›Inbox Bot', '›Waiting on you']);
    expect(screen.getByTestId('c-page').getAttribute('aria-current')).toBe('page');
    act(() => screen.getByTestId('go-report').click());
    expect(screen.getByTestId('c-page').textContent).toBe('Weekly report');
    act(() => screen.getByTestId('c-bot').click());          // the Bot level: back to its default
    expect(screen.getByTestId('c-page').textContent).toBe('Waiting on you');
    act(() => screen.getByTestId('open-todo').click());
    expect(screen.queryAllByTestId('page-crumb')).toHaveLength(0);
  });

  it('crumbs belong to the surface that set them: the next overlay never shows them', () => {
    // a surface that sets crumbs and never clears them (its cleanup runs only after the
    // next surface is painted, so the host cannot rely on it)
    function Sticky() {
      const set = useContext(OverlayCrumbsContext);
      useEffect(() => { set?.([{ label: 'Stale' }]); }, [set]);
      return null;
    }
    registerOverlay({ id: 'needs-you', render: () => <Sticky /> });
    function H2() {
      const { openOverlay } = useOverlay();
      return (<div>
        <button data-testid="open-history" onClick={() => openOverlay('needs-you')}>h</button>
        <button data-testid="open-todo" onClick={() => openOverlay('todo')}>t</button>
        <OverlayHost />
      </div>);
    }
    render(<OverlayProvider><H2 /></OverlayProvider>);
    act(() => screen.getByTestId('open-history').click());
    expect(screen.getAllByTestId('page-crumb').map((c) => c.textContent)).toEqual(['›Stale']);
    act(() => screen.getByTestId('open-todo').click());
    expect(screen.queryAllByTestId('page-crumb')).toHaveLength(0);
  });
});

describe('OverlayHost — a surface that throws stays inside its page', () => {
  function Boom(): never { throw new Error('l.data.recurrence is undefined'); }
  registerOverlay({ id: 'artifacts', render: () => <Boom /> });

  function CrashHarness() {
    const { openOverlay, closeOverlay } = useOverlay();
    return (
      <div>
        <div data-testid="rest-of-app">chat</div>
        <button data-testid="open-bad" onClick={() => openOverlay('artifacts')}>bad</button>
        <button data-testid="open-good" onClick={() => openOverlay('todo')}>good</button>
        <button data-testid="close-any" onClick={() => closeOverlay()}>close</button>
        <OverlayHost />
      </div>
    );
  }

  it('shows the error in the page, keeps the bar and the rest of the app', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    try {
      render(<OverlayProvider><CrashHarness /></OverlayProvider>);
      act(() => screen.getByTestId('open-bad').click());
      expect(screen.getByTestId('overlay-panel-error').textContent).toContain('recurrence is undefined');
      expect(screen.getByRole('heading').textContent).toBe('Outputs');   // the header survives
      expect(screen.getByTestId('rest-of-app')).toBeInTheDocument();
      // another surface opens clean: the boundary is per surface
      act(() => screen.getByTestId('open-good').click());
      expect(screen.queryByTestId('overlay-panel-error')).toBeNull();
      expect(screen.getByTestId('test-surface-content')).toBeInTheDocument();
    } finally {
      spy.mockRestore();
    }
  });
});
