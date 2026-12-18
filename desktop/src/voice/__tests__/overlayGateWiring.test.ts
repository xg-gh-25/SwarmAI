/**
 * The overlay window reaches only its own app commands (src-tauri/src/voice_policy.rs, tested with
 * rustc --test). That rule protects only while lib.rs routes every app command through it: this
 * keeps the wiring from being dropped without a test going red (the shell cannot run in CI).
 */
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const lib = readFileSync(resolve(here, '../../../src-tauri/src/lib.rs'), 'utf8');

describe('overlay command gate wiring', () => {
  it('the app invoke handler is wrapped in gate_overlay', () => {
    expect(lib).toMatch(/\.invoke_handler\(gate_overlay\(tauri::generate_handler!\[/);
    expect(lib.match(/\.invoke_handler\(/g)).toHaveLength(1);       // no second, ungated handler
  });

  it('gate_overlay asks the policy and rejects before the handler runs', () => {
    const body = lib.slice(lib.indexOf('fn gate_overlay'), lib.indexOf('pub fn run()'));
    expect(body).toContain('voice_policy::overlay_may_invoke(&label, &command)');
    expect(body.indexOf('.reject(')).toBeGreaterThan(-1);
    expect(body.indexOf('.reject(')).toBeLessThan(body.indexOf('handler(invoke)'));
  });
});
