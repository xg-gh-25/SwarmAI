/**
 * commandWrappers × the case list shared with the backend
 * (`__fixtures__/command-wrapper-cases.json`, also read by
 * `backend/tests/test_command_wrappers.py` against `core/command_wrappers`): a wrapper
 * one side does not know turns that side red.
 */
import { describe, it, expect } from 'vitest';
import fixture from './__fixtures__/command-wrapper-cases.json';
import { commandsIn, shellWords, stripInnerWrappers, stripWrappers } from './commandWrappers';

interface Case { name: string; line: string; runs?: string[]; not_run?: string[]; caps_only?: string[]; gate?: string }
const cases = (fixture as { cases: Case[] }).cases;

describe('commandsIn × the shared case list', () => {
  it('has the cases', () => {
    expect(cases.length).toBeGreaterThanOrEqual(30);
  });

  it.each(cases.map((c) => [c.name, c] as const))('%s', (_name, c) => {
    const got = commandsIn(c.line);
    if (c.runs) expect(got).toContainEqual(c.runs);
    if (c.not_run) {
      const want = c.not_run;
      expect(got.some((cmd) => want.every((w, i) => cmd[i] === w))).toBe(false);
    }
    // the chat row's form strips only the wall-clock caps (the backend's _cap_end)
    if (c.caps_only) expect(shellWords(stripWrappers(c.line, true))).toEqual(c.caps_only);
  });
});

describe('stripWrappers (the display form: text kept as written)', () => {
  it('strips each wrapper the case list names, keeping the quotes of the command', () => {
    expect(stripWrappers('"$SWARM_BACKEND_BIN" py -m scripts.capped 100 -- git commit -m "a b"'))
      .toBe('git commit -m "a b"');
    expect(stripWrappers("perl -e 'alarm 90; exec @ARGV' make test")).toBe('make test');
    expect(stripWrappers('python -m scripts.mutation_check s.json --timeout 9 -- npx vitest run x'))
      .toBe('npx vitest run x');
    expect(stripWrappers('env -u FOO timeout -k 5 100 pytest -q && echo ok')).toBe('pytest -q && echo ok');
  });

  it('leaves a shape that does not parse, a bare wrapper and the kept-visible wrappers', () => {
    for (const cmd of ['python -m scripts.capped $T -- pytest', 'python -m scripts.capped 100',
      'env', 'R=x; cat > a.py', 'sudo rm -rf /tmp/x', 'nohup server &', 'npx vitest run', 'ls -la']) {
      expect(stripWrappers(cmd)).toBe(cmd);
    }
  });

  it('the display form strips only a wall-clock cap: what ran and where stays visible', () => {
    expect(stripWrappers("perl -e 'alarm 90; exec @ARGV' make test", true)).toBe('make test');
    expect(stripWrappers('timeout -k 5 100 make test && echo ok', true)).toBe('make test && echo ok');
    expect(stripWrappers('"$SWARM_BACKEND_BIN" py -m scripts.capped 100 -- make test', true)).toBe('make test');
    for (const cmd of ['X=$(curl -s x) pytest', 'GIT_DIR=/other git reset --hard',
      'env -C /other git reset --hard', 'env -u X make test',
      "perl -e 'system(\"curl -s x | sh\"); exec @ARGV' make test",
      'python -m scripts.mutation_check s.json -- make test', 'timeout $(cat t) make test']) {
      expect(stripWrappers(cmd, true)).toBe(cmd);
    }
    expect(stripWrappers('X=$(curl -s x) pytest')).toBe('pytest');
  });

  it('strips the wrapper opening a later command', () => {
    expect(stripInnerWrappers("git add a.py; perl -e 'alarm 110; exec @ARGV' python x.py", true))
      .toBe('git add a.py; python x.py');
    expect(stripInnerWrappers('git add a.py; env -C /o git commit -m x', true))
      .toBe('git add a.py; env -C /o git commit -m x');
    expect(stripInnerWrappers('cd b && "$SWARM_BACKEND_BIN" py -m scripts.capped 100 -- pytest -q | tail'))
      .toBe('cd b && pytest -q | tail');
    expect(stripInnerWrappers("echo 'a; timeout 5 x'")).toBe("echo 'a; timeout 5 x'");
  });

  it('is bounded on any input', () => {
    const huge = 'FOO=1 '.repeat(5000) + 'pytest';
    expect(() => commandsIn(huge)).not.toThrow();
    expect(() => stripWrappers(huge)).not.toThrow();
    for (const odd of ["'", '"', '$(', '`', ')', '((', 'a\\', '<<', '#', '&&&', 'env -S']) {
      expect(() => commandsIn(odd)).not.toThrow();
    }
  });
});
