import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { join } from 'node:path';
import { freshTab } from './chat-helpers';
import { fillRepo } from './walk-repo';

// The scripted model (fixtures/model/scripts/hive-landing.yaml) merges the change as a
// return-land does; the card and the Canvas are the app's own.
const TITLE = 'Say how often to sign in';

/** Put the turn's stored card back to what an earlier version kept when git did not answer in
 *  time: no landing, one line for each of 17 repositories. */
const UNREAD = `
import json, sqlite3, sys
db = sqlite3.connect(sys.argv[1], timeout=20)
for rid, text in db.execute("SELECT id, content FROM messages WHERE content LIKE '%\\"landed\\"%'").fetchall():
    blocks = json.loads(text)
    for b in blocks:
        if b.get("type") == "turn_changes":
            b.update(landed=[], unknown=[{"repo": f"repo-{i}", "reason": "timeout"} for i in range(17)])
    db.execute("UPDATE messages SET content = ? WHERE id = ?", (json.dumps(blocks), rid))
db.commit()
print(db.total_changes)
`;

test('what a chat brought in from a Hive is on its card and in its Canvas', { tag: '@start:bound-repo' }, async ({ page }) => {
  test.setTimeout(180_000);
  fillRepo();
  const { input } = await freshTab(page);
  await input.fill('bring it in [fm:hive-landing]');
  await input.press('Enter');
  await expect(page.getByTestId('turn-result').filter({ visible: true }).last()).toContainText("The Hive's change is in main.", { timeout: 60_000 });

  const card = page.getByTestId('turn-changes').filter({ visible: true });
  const landing = card.getByTestId('turn-landing');
  const whole = async () => {
    await expect(card).toHaveCount(1);
    await expect(landing).toContainText(TITLE);
    await expect(landing.getByTestId('landing-repo')).toHaveText('walk-repo');
    await expect(landing.getByTestId('landing-state')).toHaveText('on main');
    await expect(card.getByTestId('changes-unread')).toHaveCount(0);
    await expect(card).not.toContainText('so_0123456789ab');
  };
  await whole();
  await landing.getByRole('button', { name: 'Show diff' }).click();
  await expect(landing.getByTestId('change-diff')).toContainText('+Sign in once a day.');

  const rail = page.getByTestId('canvas-resident-rail');
  if (await rail.isVisible()) await rail.click();
  await page.getByTestId('canvas-tab-changes').click();
  const row = page.getByTestId('changes-nav').getByTestId('changes-landing');
  await expect(row).toHaveCount(1);
  await expect(row).toContainText(TITLE);
  await row.click();
  await expect(page.getByTestId('changes-detail-title')).toContainText(`${TITLE}· walk-repo · 1 commit · on main`);
  await expect(page.getByTestId('changes-patch')).toContainText('+Sign in once a day.');

  // the same turn, had its landing not been read in time: one line, until it is looked at
  const changed = execFileSync('python3', ['-c', UNREAD, join(process.env.SWARM_DATA_DIR!, 'data.db')]).toString();
  expect(Number(changed)).toBeGreaterThan(0);
  let answer = () => {};
  const held = new Promise<void>((go) => { answer = go; });
  let asked = 0;
  await page.route('**/turns/*/landings', async (route) => { asked += 1; await held; await route.continue(); });
  await page.reload();
  await expect(card.getByTestId('changes-unread')).toHaveText('Reading what this turn merged…');
  answer();
  await whole();
  // and it stays: the card is whole from the start, nothing is read again
  await page.reload();
  await whole();
  expect(asked).toBe(1);
});
