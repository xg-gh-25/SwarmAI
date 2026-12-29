/**
 * Nav visual-system ratchet — the Left Nav, OverlayHost and every overlay move onto
 * ONE type scale, ONE palette and ONE button scale (design
 * left-nav-backend-and-visual-system.md V1–V6, V4).
 *
 * Methodology: a static scan of the files below. Per file it counts what bypasses
 * the system:
 *   fontPx     hand-written pixel font sizes (text-[Npx], inline fontSize)
 *   twText     Tailwind's own text sizes (text-xs … text-2xl); the nav uses
 *              text-meta / small / body / heading / title / display instead
 *   hex        literal colours (#rgb… / rgb()), a var(--x, #fallback) fallback excepted
 *   palette    Tailwind palette colours (bg-red-500, text-amber-400, bg-white …)
 *   weight     font-medium / font-bold (the system has 400 and 600 only)
 *   rawButton  a <button> that draws its own chrome (bg / border / rounding / padding)
 *              without btn-* / icon-btn; text or glyph links, clickable list rows
 *              (text-left / w-full), tabs, segments and switches excepted
 *   emoji      colour emoji (Emoji_Presentation or a VS16 emoji); icons are Material Symbols
 * The counts must EQUAL `KNOWN`: a new bypass fails, and so does a fixed one still
 * listed. Each migrated file drops to zero; the system is done when KNOWN is empty.
 */
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const SRC = join(__dirname, '..');

export const FILES = [
  'components/layout/ThreeColumnLayout.tsx',
  'components/layout/LeftNav.tsx',
  'components/layout/SwarmFlow.tsx',
  'components/layout/SettingsRail.tsx',
  'components/layout/OverlayHost.tsx',
  'components/layout/overlayShell.tsx',
  'components/layout/OverlayState.tsx',
  'components/places/chats/ChatsPage.tsx',
  'components/places/chats/DayList.tsx',
  'components/places/chats/ChatRow.tsx',
  'components/places/chats/ChatMenu.tsx',
  'components/places/chats/Found.tsx',
  'components/places/chats/MadeFiles.tsx',
  'components/places/chats/Picture.tsx',
  'components/places/chats/ReadChat.tsx',
  'components/places/chats/Conversation.tsx',
  'components/places/outputs/OutputsPage.tsx',
  'components/places/outputs/Cards.tsx',
  'components/places/outputs/Listed.tsx',
  'components/places/outputs/Picture.tsx',
  'components/places/outputs/About.tsx',
  'components/places/outputs/WorkPanel.tsx',
  'components/settings/SettingsTabs.tsx',
  'components/settings/SurfaceFrame.tsx',
  'components/settings/SurfacePanel.tsx',
  'components/settings/SurfaceTable.tsx',
  'components/settings/kit.tsx',
  'components/settings/AllowPage.tsx',
  'components/settings/ShipGrants.tsx',
  'components/settings/ChannelsPage.tsx',
  'components/settings/everyday/EverydayPage.tsx',
  'components/settings/everyday/NotificationsPart.tsx',
  'components/settings/everyday/VoicePart.tsx',
  'components/settings/everyday/FoldersPart.tsx',
  'components/settings/account/AccountPage.tsx',
  'components/settings/account/StateCard.tsx',
  'components/settings/account/SignInRows.tsx',
  'components/settings/account/ModelsPart.tsx',
  'components/settings/account/MoreModels.tsx',
  'components/settings/account/AdminPart.tsx',
  'components/settings/app/AppPage.tsx',
  'components/settings/app/UpdateRow.tsx',
  'components/settings/app/HourlyBackup.tsx',
  'components/settings/app/GetBack.tsx',
  'components/settings/app/GithubBackup.tsx',
  'components/settings/PollinateTab.tsx',
  'components/layout/NeedsYouRow.tsx',
  'components/layout/LibraryTree.tsx',
  'components/places/brain/AddKnowledge.tsx',
  'components/places/brain/AllKnowledge.tsx',
  'components/places/brain/betterAudit.tsx',
  'components/places/brain/betterCauses.tsx',
  'components/places/brain/betterChecks.tsx',
  'components/places/brain/betterFixes.tsx',
  'components/places/brain/betterHow.tsx',
  'components/places/brain/betterLearned.tsx',
  'components/places/brain/betterLevel.tsx',
  'components/places/brain/betterParts.tsx',
  'components/places/brain/betterRecall.tsx',
  'components/places/brain/betterTrace.tsx',
  'components/places/brain/betterUnits.tsx',
  'components/places/brain/betterUseful.tsx',
  'components/places/brain/BetterView.tsx',
  'components/places/brain/BrainList.tsx',
  'components/places/brain/BrainMap.tsx',
  'components/places/brain/BrainPage.tsx',
  'components/places/brain/Distribution.tsx',
  'components/places/brain/Evaluation.tsx',
  'components/places/brain/GeneralBrain.tsx',
  'components/places/brain/HomeView.tsx',
  'components/places/brain/Honeycomb.tsx',
  'components/places/brain/HowItRuns.tsx',
  'components/places/brain/KnowledgeEntry.tsx',
  'components/places/brain/libraryFresh.tsx',
  'components/places/brain/libraryHow.tsx',
  'components/places/brain/libraryMounts.tsx',
  'components/places/brain/librarySearch.tsx',
  'components/places/brain/libraryTopics.tsx',
  'components/places/brain/LibraryView.tsx',
  'components/places/brain/memoryEntries.tsx',
  'components/places/brain/memoryEntryText.tsx',
  'components/places/brain/memoryFiles.tsx',
  'components/places/brain/memoryHow.tsx',
  'components/places/brain/memorySearch.tsx',
  'components/places/brain/MemoryView.tsx',
  'components/places/brain/OneBrain.tsx',
  'components/places/brain/Parts.tsx',
  'components/places/brain/ProjectAgent.tsx',
  'components/places/brain/Prose.tsx',
  'components/places/brain/Repositories.tsx',
  'components/places/brain/SearchBrains.tsx',
  'components/places/brain/Withdraw.tsx',
  'components/layout/StarterMaterial.tsx',
  'components/layout/NewBrainOverlay.tsx',
  'components/layout/BotDrafts.tsx',
  'components/places/needs/NeedsPage.tsx',
  'components/places/needs/Hero.tsx',
  'components/places/needs/decisions.tsx',
  'components/places/needs/FileDecisions.tsx',
  'components/places/needs/StagedChanges.tsx',
  'components/places/needs/parts.tsx',
  'components/places/needs/Elsewhere.tsx',
  'components/places/needs/OwnList.tsx',
  'components/places/needs/TodoRow.tsx',
  'components/places/needs/TodoFacts.tsx',
  'components/places/needs/TodoEdit.tsx',
  'components/places/needs/QuietLists.tsx',
  'components/bots/BotsContent.tsx',
  'components/bots/HomePage.tsx',
  'components/bots/InboxPage.tsx',
  'components/bots/followed.tsx',
  'components/bots/GithubPage.tsx',
  'components/bots/SignalsPage.tsx',
  'components/bots/ReviewPage.tsx',
  'components/bots/WorkPage.tsx',
  'components/bots/JobsPage.tsx',
  'components/bots/GearPage.tsx',
  'components/bots/AddPage.tsx',
  'components/bots/roster.tsx',
  'components/bots/kit.tsx',
  'components/bots/publish/PublishPage.tsx',
  'components/bots/publish/NoteCard.tsx',
  'components/bots/publish/NotePage.tsx',
  'components/bots/publish/WindowCard.tsx',
  'components/bots/publish/ReadIn.tsx',
  'components/bots/publish/Topics.tsx',
  'components/bots/publish/Comments.tsx',
  'components/bots/publish/Learned.tsx',
  'components/bots/publish/Published.tsx',
  'components/bots/publish/Settings.tsx',
  'components/bots/publish/fields.tsx',
  'components/bots/publish/SetUp.tsx',
  'components/bots/reply.tsx',
  'components/bots/decisions.tsx',
  'components/inbox/parts.tsx',
  'components/inbox/SentLane.tsx',
  'components/inbox/ChannelSettings.tsx',
  'components/inbox/FeedEditor.tsx',
  'components/layout/CapabilitiesOverlay.tsx',
  'components/layout/capabilities/AppsView.tsx',
  'components/layout/capabilities/SkillsView.tsx',
  'components/layout/capabilities/SkillPanel.tsx',
  'components/layout/capabilities/ExpertsView.tsx',
  'components/layout/capabilities/ConnectionsView.tsx',
  'components/usage/UsageView.tsx',
  'components/usage/Spend.tsx',
  'components/usage/Where.tsx',
  'components/usage/Largest.tsx',
  'pages/eval/EvalOverlay.tsx',
  'pages/eval/OverviewTab.tsx',
  'pages/eval/CasesTab.tsx',
  'pages/eval/OnlineTab.tsx',
  'pages/eval/MethodTab.tsx',
  'pages/eval/JudgesTab.tsx',
  'pages/eval/GuideTab.tsx',
  'pages/eval/ui.tsx',
  'components/swarm-out/RunBoard.tsx',
  'components/swarm-out/HistoryView.tsx',
  'components/swarm-out/IdleHero.tsx',
  'components/swarm-out/SwarmOutDashboard.tsx',
  'components/swarm-out/home/DoneSection.tsx',
  'components/swarm-out/home/FirstLine.tsx',
  'components/swarm-out/home/InChats.tsx',
  'components/swarm-out/home/PipesBar.tsx',
  'components/swarm-out/home/ReadNote.tsx',
  'components/swarm-out/home/Segs.tsx',
  'components/swarm-out/home/SettingsView.tsx',
  'components/swarm-out/home/Waits.tsx',
  'components/swarm-out/home/Week.tsx',
  'components/swarm-out/home/WeekCards.tsx',
  'components/swarm-out/home/runLines.tsx',
  'components/swarm-out/home/settings/AccountLine.tsx',
  'components/swarm-out/home/settings/AddMachine.tsx',
  'components/swarm-out/home/settings/Ec2Row.tsx',
  'components/swarm-out/home/settings/ElasticRow.tsx',
  'components/swarm-out/home/settings/SshMachineRow.tsx',
  'components/swarm-out/home/settings/SshMachines.tsx',
  'components/swarm-out/home/settings/parts.tsx',
  'components/swarm-out/home/settings/rename.tsx',
  'components/swarm-out/CostSection.tsx',
  'components/swarm-out/HiveGuide.tsx',
  'components/settings/hiveComponents.tsx',
  'components/settings/HiveBrains.tsx',
  'components/swarm-out/RunOverlay.tsx',
  'components/swarm-out/run/RunPage.tsx',
  'components/swarm-out/run/RunBody.tsx',
  'components/swarm-out/run/RunFacts.tsx',
  'components/swarm-out/run/RunTries.tsx',
  'components/swarm-out/run/RunFiles.tsx',
  'components/swarm-out/list/TaskCard.tsx',
  'components/swarm-out/list/RunRow.tsx',
  'components/swarm-out/list/RunWay.tsx',
  'components/swarm-out/list/DoneList.tsx',
  'components/swarm-out/list/SessionRuns.tsx',
  'components/swarm-out/SwarmOutWaitCard.tsx',
  'components/swarm-out/run/SessionHead.tsx',
  'components/swarm-out/run/SessionEmpty.tsx',
  'components/swarm-out/run/ChatStrip.tsx',
  'components/swarm-out/RunStateBar.tsx',
  'components/swarm-out/RunResult.tsx',
  'components/swarm-out/RunChanges.tsx',
  'components/swarm-out/RunSide.tsx',
  'components/swarm-out/RunRecord.tsx',
  'components/swarm-out/RunActions.tsx',
  'components/swarm-out/funnel.tsx',
  'components/swarm-out/popParts.tsx',
  'components/swarm-out/EndLine.tsx',
  'components/overlay/index.tsx',
  'components/workspace-explorer/WorkspaceOverlay.tsx',
  'components/workspace-explorer/RepoPane.tsx',
  'components/workspace-explorer/workspaceParts.tsx',
  'components/workspace-explorer/WorkspaceExplorer.tsx',
  'components/workspace-explorer/ExplorerHeader.tsx',
  'components/workspace-explorer/VirtualizedTree.tsx',
  'components/workspace-explorer/TreeNodeRow.tsx',
  'components/workspace-explorer/ZoneSeparator.tsx',
  'components/workspace-explorer/FileContextMenu.tsx',
  'components/workspace-explorer/OpenFileButton.tsx',
  'components/sees/SeesPanel.tsx',
  'components/sees/SeesCanvas.tsx',
  'pages/chat/components/TSCCPopoverButton.tsx',
  'pages/chat/components/WelcomeScreen.tsx',
  'pages/chat/components/ChatStarter.tsx',
  'pages/chat/components/ChatHeader.tsx',
  'pages/chat/components/SessionTabBar.tsx',
  'pages/chat/components/AlertsPill.tsx',
  'pages/chat/components/TabStatusIndicator.tsx',
];

const B = '(?<![\\w-])';
const E = '(?![\\w-])';
const PATTERNS = {
  fontPx: new RegExp(`${B}text-\\[\\d+(?:\\.\\d+)?px\\]${E}|fontSize\\s*:`, 'g'),
  twText: new RegExp(`${B}text-(?:xs|sm|base|lg|xl|2xl)${E}`, 'g'),
  hex: /#[0-9a-fA-F]{3,8}\b(?![\w-])|rgba?\(/g,
  palette: new RegExp(`${B}(?:bg|text|border|ring|from|to|fill|stroke)-(?:white|black|(?:red|green|blue|gray|slate|zinc|neutral|amber|yellow|orange|emerald|teal|cyan|sky|indigo|violet|purple|pink|rose|lime|stone)-\\d{2,3})(?:/\\d+)?${E}`, 'g'),
  weight: new RegExp(`${B}font-(?:medium|bold)${E}`, 'g'),
  emoji: /\p{Emoji_Presentation}|\uFE0F/gu,
} as const;

type Kind = keyof typeof PATTERNS | 'rawButton';

function stripFallbacks(s: string): string {
  // var(--x, #abc) — the fallback only shows when the theme variable is missing
  return s.replace(/var\(--[\w-]+\s*,\s*#[0-9a-fA-F]{3,8}\s*\)/g, 'var()');
}

/** The attribute text of each `<button …>` opening tag (brace-aware: an arrow
 *  function's `=>` inside `{…}` does not end the tag). */
function buttonTags(s: string): string[] {
  const out: string[] = [];
  let i = s.indexOf('<button');
  while (i >= 0) {
    let depth = 0;
    let j = i + 7;
    for (; j < s.length; j++) {
      const c = s[j];
      if (c === '{') depth++;
      else if (c === '}') depth--;
      else if (c === '>' && depth === 0) break;
    }
    out.push(s.slice(i + 7, j));
    i = s.indexOf('<button', j);
  }
  return out;
}

/** A button that draws its own chrome (a background, border, rounding or padding)
 *  instead of using the btn-* / icon-btn scale. A plain text or glyph link is not
 *  counted, nor are tabs and segments (role tab / radio), nor switches (role switch). */
function rawButtons(s: string): number {
  let n = 0;
  for (const attrs of buttonTags(s)) {
    if (/role=["{]['"]?(?:tab|radio|switch)\b/.test(attrs)) continue;
    if (/(?<![\w-])data-viz(?![\w-])/.test(attrs)) continue;   // a chart mark that is clickable
    const cls = /className=(?:"([^"]*)"|\{([\s\S]*)\})/.exec(attrs);
    const text = cls ? (cls[1] ?? cls[2] ?? '') : '';
    if (/(?<![\w-])(?:btn-(?:sm|md|lg)|icon-btn(?:-lg)?)(?![\w-])/.test(text)) continue;
    if (/(?<![\w:-])(?:text-left|w-full)(?![\w-])/.test(text)) continue;   // a clickable list row
    if (/(?<![\w:-])(?:bg-|border(?![\w-]*-(?:b|t|l|r)-0)|rounded|px-|py-|p-\d|shadow)/.test(text)) n += 1;
  }
  return n;
}

export function measure(): Record<string, Partial<Record<Kind, number>>> {
  const out: Record<string, Partial<Record<Kind, number>>> = {};
  for (const rel of FILES) {
    let s: string;
    try { s = readFileSync(join(SRC, rel), 'utf8'); } catch { continue; }
    const clean = stripFallbacks(s);
    const row: Partial<Record<Kind, number>> = {};
    for (const [k, re] of Object.entries(PATTERNS)) {
      const n = (k === 'hex' ? clean : s).match(re)?.length ?? 0;
      if (n) row[k as Kind] = n;
    }
    const rb = rawButtons(s);
    if (rb) row.rawButton = rb;
    if (Object.keys(row).length) out[rel] = row;
  }
  return out;
}

// The measured baseline (2026-10-23). Only shrinks: a migrated file drops out.
// The Inbox part chips are not new: until their unused wide form (a list row, which this
// check leaves out) was deleted, its classes hid the chip's from the measure.
const KNOWN: Record<string, Partial<Record<Kind, number>>> = {
  'components/inbox/parts.tsx': { rawButton: 1 },
};

describe('nav visual system', () => {
  it('bypass counts equal the known baseline (a ratchet: only shrink it)', () => {
    expect(measure()).toEqual(KNOWN);
  });

  it('the shared overlay components themselves use only the system', () => {
    expect(measure()['components/overlay/index.tsx']).toBeUndefined();
  });

  it('the type scale and zone colours are defined once in index.css', () => {
    const css = readFileSync(join(SRC, 'index.css'), 'utf8');
    for (const t of ['meta', 'small', 'body', 'heading', 'title', 'display']) {
      expect(css).toMatch(new RegExp(`--text-${t}:\\s*\\d+px;`));
      expect(css).toMatch(new RegExp(`--text-${t}--line-height:\\s*\\d+px;`));
    }
    for (const z of ['cognitive', 'work', 'system']) {
      expect(css.match(new RegExp(`--color-zone-${z}:\\s*#[0-9a-fA-F]{6};`, 'g'))?.length).toBe(2);
    }
  });
});
