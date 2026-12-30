import { expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';

/** Fill the repository of the `bound-repo` start state (beside the app's workspace, bound to a
 *  Brain by fixtures/bound_repo/seed.py): one commit, on main. */
export function fillRepo() {
  const data = process.env.SWARM_DATA_DIR;
  expect(data, 'the app target sets SWARM_DATA_DIR').toBeTruthy();
  const repo = join(data!, 'walk-repo');
  rmSync(repo, { recursive: true, force: true });              // both windows walk in one app
  mkdirSync(repo, { recursive: true });
  const git = (...a: string[]) => execFileSync('git', ['-C', repo, ...a]);
  git('init', '-q', '-b', 'main');
  git('config', 'user.name', 'walk');
  git('config', 'user.email', 'walk@example.invalid');
  for (const n of ['one', 'two', 'three']) writeFileSync(join(repo, `${n}.md`), `page ${n}\n`);
  writeFileSync(join(repo, 'README.md'), 'the old words\n');
  git('add', '-A');
  git('commit', '-qm', 'start');
  writeFileSync(join(data!, 'walk.png'), Buffer.from(PNG, 'base64'));
}
