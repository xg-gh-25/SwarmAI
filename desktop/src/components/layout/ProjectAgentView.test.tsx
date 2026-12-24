/**
 * ProjectAgentView — what a Brain is and the person's requirements for it, read from its
 * DDD, on its Project Agent page (design docs/design/2026-12-01-project-agent-from-ddd.md §4).
 *
 * Questions, one per test:
 * - is the identity shown, then the policies in order, each whole with the file and line it
 *   comes from (a click opens the file), and does a long list start folded?
 * - when the Brain has none, is there no list but a line saying how a requirement arrives,
 *   and does a Brain without an identity say what is missing?
 * - does the gates line say the gates run only in sessions sent to a Hive?
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import i18n from '../../i18n';
import type { ProjectAgent } from '../../services/ddd';
import { ProjectAgentView } from './ProjectAgentView';

const base: ProjectAgent = { path: 'project-agent.yaml', identity: 'The brain of the Demo service.', problems: [], modes: [] };
const policy = (n: number) => ({ text: `[decision] **Policy ${n}** Policy ${n} holds.`, path: '2-understanding/PROJECT.md', line: 10 + n });

describe('ProjectAgentView identity and policies', () => {
  beforeEach(async () => { await i18n.changeLanguage('en'); });

  it('shows the identity, then the policies in order with their source', () => {
    const opened = vi.fn();
    document.addEventListener('swarm:open-file', opened);
    render(<ProjectAgentView brain="SwarmAI" onRevise={() => {}} agent={{ ...base, policies: [policy(1), policy(2)] }} />);
    expect(screen.getByTestId('pa-identity')).toHaveTextContent('The brain of the Demo service.');
    const list = screen.getByTestId('pa-policies');
    expect(list).toHaveTextContent('Your requirements for this Brain, from what it knows (2)');
    expect(list).toHaveAttribute('open');
    expect(screen.getByTestId('pa-policy-0')).toHaveTextContent('Policy 1 holds.');
    expect(screen.getByTestId('pa-policy-source-1')).toHaveTextContent('PROJECT.md:12');
    // after the identity on the page
    expect(screen.getByTestId('pa-identity').compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(screen.getByTestId('pa-policy-source-0'));
    expect((opened.mock.calls[0][0] as CustomEvent).detail.path).toBe('Projects/SwarmAI/2-understanding/PROJECT.md');
    document.removeEventListener('swarm:open-file', opened);
    render(<ProjectAgentView brain="SwarmAI" onRevise={() => {}}
      agent={{ ...base, policies: [1, 2, 3, 4, 5, 6].map(policy) }} />);
    expect(screen.getAllByTestId('pa-policies')[1]).not.toHaveAttribute('open');
  });

  it('says how a requirement arrives when there is none, and when the identity is missing', () => {
    render(<ProjectAgentView brain="SwarmAI" onRevise={() => {}} agent={{ ...base, identity: '', policies: [] }} />);
    expect(screen.queryByTestId('pa-policies')).toBeNull();
    expect(screen.getByTestId('pa-policies-empty')).toHaveTextContent('from now on');
    expect(screen.getByTestId('pa-identity-missing')).toHaveTextContent('What this DDD is');
  });

  it('renders the identity as Markdown, not with its ** and backticks as characters', () => {
    render(<ProjectAgentView brain="SwarmAI" onRevise={() => {}}
      agent={{ ...base, identity: 'The brain of the **Demo service**, a `code-repo` asset.', policies: [] }} />);
    const id = screen.getByTestId('pa-identity');
    expect(id.querySelector('strong')?.textContent).toBe('Demo service');
    expect(id.querySelector('code')?.textContent).toBe('code-repo');
    expect(id.textContent).not.toContain('**');
  });

  it('says gates run only on a Hive', () => {
    render(<ProjectAgentView brain="SwarmAI" onRevise={() => {}} agent={{ ...base, gates: ['no_git_push'], policies: [policy(1)] }} />);
    expect(screen.queryByTestId('pa-policies-empty')).toBeNull();
    expect(screen.getByTestId('pa-gates')).toHaveTextContent('sent to a Hive');
    expect(screen.getByTestId('pa-gates')).toHaveTextContent('no_git_push');
  });
});
