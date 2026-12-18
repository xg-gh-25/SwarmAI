/**
 * commandWrappers — which words in front of a shell command run the command instead of
 * being it, for the chat strips (turnView's display and detection, turnZones' rows).
 *
 * The same definition as `backend/core/command_wrappers.py` for the wrappers both sides
 * strip, kept in lockstep by one case list (`__fixtures__/command-wrapper-cases.json`,
 * read by this module's test and by `backend/tests/test_command_wrappers.py`):
 * env assignments (`FOO=1`, `X=$(pwd)`), `env` with its options (`-u X`, `-i`),
 * `nice [-n N]`, `time`, `timeout` / `gtimeout [opts] DUR`, the perl `@ARGV` cap, and the
 * backend runners `<python> -m scripts.capped <seconds> [--] CMD` and
 * `<python> -m scripts.mutation_check <spec> [options] -- CMD` (`<python>`: an
 * interpreter by name or path, or the backend program, `$SWARM_BACKEND_BIN [py]`).
 *
 * Never stripped here, unlike the gates: `sudo`, `nohup`, `command`, `exec`, `xargs`,
 * `npx` and the other package runners: they say how the command runs.
 *
 * Fail closed: a shape that does not parse (a cap given as a variable, a runner with
 * nothing after it) is left as it is, and a wrapper with no command after it is the
 * command.
 *
 * The chat rows (`stripWrappers(cmd, true)`) strip only the wall-clock caps, as the
 * backend's `_cap_end` does for the rerun nudge: the rest says what ran and where.
 *
 * @exports stripWrappers, stripInnerWrappers, commandsIn, shellWords, MAX_LINE_CHARS
 */

/** A command line is read within its first 4 KB (as the backend reads it). */
export const MAX_LINE_CHARS = 4096;
const SUBST_WORD = '$(...)';
const WORD_BREAK = ' \t\r\n;&|()<>';

interface Word {
  /** The word as the shell passes it on: quotes removed, escapes applied. */
  text: string;
  /** Offset of its first character in the command. */
  start: number;
  /** It holds code: a command substitution, backticks or a process substitution. */
  code: boolean;
}

/** The words of *cmd* up to its first unquoted separator (`; & | ( ) newline`), with
 *  offsets. A `$(…)` or backtick span stays inside its word. */
function leadingWords(cmd: string): Word[] {
  const out: Word[] = [];
  let i = 0;
  const n = Math.min(cmd.length, MAX_LINE_CHARS);
  while (i < n) {
    while (i < n && (cmd[i] === ' ' || cmd[i] === '\t')) i += 1;
    if (i >= n) break;
    const c = cmd[i];
    if (c === '\n' || c === ';' || c === '|' || c === '(' || c === ')' || c === '#') break;
    if (c === '&' && cmd[i + 1] !== '>') break;
    if (cmd.startsWith('<<', i)) break;
    const start = i;
    let text = '';
    let code = false;
    let depth = 0;
    let quote = '';
    for (; i < n; i += 1) {
      const ch = cmd[i];
      if (quote === "'") {
        if (ch === "'") quote = '';
        else text += ch;
        continue;
      }
      if (ch === '\\' && i + 1 < n) {
        const next = cmd[i + 1];
        if (quote === '"' && !'"\\$`\n'.includes(next)) text += ch;
        if (next !== '\n') text += next;
        i += 1;
        continue;
      }
      if (quote === '"' && ch === '"') { quote = ''; continue; }
      if (cmd.startsWith('$(', i) || ((ch === '<' || ch === '>') && cmd[i + 1] === '(')) {
        code = true;
        depth += 1;
        text += cmd.slice(i, i + 2);
        i += 1;
        continue;
      }
      if (ch === '`') { code = true; text += ch; continue; }
      if (depth > 0) {
        if (ch === ')') depth -= 1;
        text += ch;
        continue;
      }
      if (quote === '"') { text += ch; continue; }
      if (ch === "'" || ch === '"') { quote = ch; continue; }
      if (ch === ' ' || ch === '\t' || ch === '\n' || ch === ';' || ch === '|' || ch === '(' || ch === ')') break;
      if (ch === '&' && cmd[i + 1] !== '>' && !/[<>]$/.test(text)) break;
      text += ch;
    }
    out.push({ text, start, code });
  }
  return out;
}

const basename = (w: string): string => w.replace(/\\/g, '/').replace(/\/+$/, '').split('/').pop() ?? w;

/** `NAME=value` (the backend's rule: the name, `_` removed, is letters or digits). */
const isAssignment = (w: string): boolean => {
  if (w.startsWith('-')) return false;
  const eq = w.indexOf('=');
  if (eq < 0) return false;
  const name = w.slice(0, eq).replace(/_/g, '');
  return name.length > 0 && /^[A-Za-z0-9]+$/.test(name);
};

/** Each option wrapper's options that take a value: short letters, and long forms. */
const VALUE_LETTERS: Record<string, string> = { env: 'uCSaP', nice: 'n', time: 'of' };
const VALUE_OPTS: Record<string, Set<string>> = {
  env: new Set(['-u', '--unset', '-C', '--chdir']),
  nice: new Set(['-n', '--adjustment']),
  time: new Set(['-o', '--output', '-f', '--format']),
};
const NOARG_WRAPPERS = new Set(['sudo', 'env', 'command', 'nice', 'nohup', 'time']);
const DURATION_WRAPPERS = new Set(['timeout', 'gtimeout']);
const TIMEOUT_VALUE_OPTS = new Set(['-s', '--signal', '-k', '--kill-after']);

/** Index past wrapper *name*'s own options from `w[i]` on, or -1 at an `env -S` /
 *  `--split-string` option (its STRING holds the command: not read here). */
function optionsEnd(name: string, w: string[], i: number): number {
  const letters = VALUE_LETTERS[name] ?? '';
  const values = VALUE_OPTS[name] ?? new Set<string>();
  while (i < w.length && w[i].startsWith('-') && w[i] !== '-') {
    const o = w[i];
    if (o === '--') return i + 1;
    if (o.startsWith('--')) {
      if (name === 'env' && (o === '--split-string' || o.startsWith('--split-string='))) return -1;
      i += values.has(o) ? 2 : 1;
      continue;
    }
    const cluster = o.slice(1);
    const k = [...cluster].findIndex((ch) => letters.includes(ch));
    if (k < 0) { i += 1; continue; }
    if (name === 'env' && cluster[k] === 'S') return -1;
    i += cluster.slice(k + 1) ? 1 : 2;
  }
  return i;
}

const PYTHON_RE = /^(?:python[0-9.]*|py)(?:\.exe)?$/i;
/** The perl cap that only arms an alarm and execs its arguments (the backend's _PERL_CAP_RE). */
const PERL_CAP_RE = /^\s*alarm\s+\d+\s*;\s*exec\s+@ARGV\s*;?\s*$/;
const BACKEND_REFS = new Set(['$SWARM_BACKEND_BIN', '${SWARM_BACKEND_BIN}']);
const BACKEND_NAMES = new Set(['swarmai-agent', 'python-backend']);

const isBackendProgram = (w: string): boolean =>
  BACKEND_NAMES.has(basename(w).toLowerCase().replace(/\.exe$/, ''));

/** `[module, index after it]` of `<python> [options] -m MODULE …`, else null. */
function pythonModule(w: string[], at: number): [string, number] | null {
  if (at >= w.length) return null;
  let i = at + 1;
  if (BACKEND_REFS.has(w[at]) || isBackendProgram(w[at])) {
    if (w[i] === 'py') i += 1;
  } else if (!PYTHON_RE.test(basename(w[at]))) {
    return null;
  }
  while (i < w.length) {
    const t = w[i];
    if (!t.startsWith('-') || t.startsWith('--') || t === '-') return null;
    const letters = t.slice(1);
    for (let k = 0; k < letters.length; k += 1) {
      const ch = letters[k];
      if (ch === 'm') {
        if (letters.slice(k + 1)) return [letters.slice(k + 1), i + 1];
        return i + 1 < w.length ? [w[i + 1], i + 2] : null;
      }
      if (ch === 'c') return null;
      if (ch === 'X' || ch === 'W') {
        if (!letters.slice(k + 1)) i += 1;
        break;
      }
    }
    i += 1;
  }
  return null;
}

const isSeconds = (w: string): boolean =>
  /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(w) && Number(w) > 0;

/** Where the command starts in a backend runner at `w[at]` (scripts.capped,
 *  scripts.mutation_check), or null. (The perl cap is unwrapIndex's: the backend also has
 *  a strict form of it, for its gate readers that judge any other perl code.) */
function runnerEnd(w: string[], at: number): number | null {
  if (at >= w.length) return null;
  const found = pythonModule(w, at);
  if (!found) return null;
  const [module, after] = found;
  let i = after;
  if (module === 'scripts.capped') {
    if (i >= w.length || !isSeconds(w[i])) return null;
    i += 1;
    if (w[i] === '--') i += 1;
    return i < w.length ? i : null;
  }
  if (module === 'scripts.mutation_check') {
    const dash = w.indexOf('--', i);
    return dash >= 0 && dash + 1 < w.length ? dash + 1 : null;
  }
  return null;
}

/** The index of the word that is the command, past every wrapper in front of it
 *  (`w.length` when nothing but wrappers is there). *capsOnly*: past the wall-clock caps
 *  only (`timeout DUR`, the perl alarm cap, `scripts.capped N`: the backend's `_cap_end`),
 *  so an assignment, `env`, `nice` or another runner, which change what runs or where,
 *  stay part of the command. */
function unwrapIndex(w: string[], capsOnly = false): number {
  let i = 0;
  while (i < w.length) {
    const runner = runnerEnd(w, i);
    if (runner !== null && (!capsOnly || pythonModule(w, i)?.[0] === 'scripts.capped')) { i = runner; continue; }
    const t = w[i];
    const base = basename(t);
    if (capsOnly && base === 'perl') {
      if (w.length > i + 3 && w[i + 1] === '-e' && PERL_CAP_RE.test(w[i + 2])) { i += 3; continue; }
      break;
    }
    if (capsOnly && !DURATION_WRAPPERS.has(base)) break;
    if (isAssignment(t)) { i += 1; continue; }
    if (base === 'env' || base === 'nice' || base === 'time') {
      const j = optionsEnd(base, w, i + 1);
      if (j < 0) break;
      i = j;
      continue;
    }
    if (DURATION_WRAPPERS.has(base)) {
      let j = i + 1;
      while (j < w.length && w[j].startsWith('-')) j += TIMEOUT_VALUE_OPTS.has(w[j]) && j + 1 < w.length ? 2 : 1;
      if (j < w.length && w[j] !== 'git' && !NOARG_WRAPPERS.has(w[j]) && !DURATION_WRAPPERS.has(w[j])) j += 1;
      i = j;
      continue;
    }
    if (base === 'perl') {
      // any perl script that runs its arguments (`exec @ARGV`) is a cap, as the gates read it
      let j = i + 1;
      let script: string | null = null;
      while (j < w.length && w[j].startsWith('-')) {
        const o = w[j];
        if (!o.startsWith('--') && /[eE]$/.test(o) && j + 1 < w.length) { script = w[j + 1]; j += 2; continue; }
        j += 1;
      }
      if (script !== null && script.includes('@ARGV') && j < w.length) { i = j; continue; }
      break;
    }
    break;
  }
  return i;
}

/** *cmd* from the command its leading wrappers run: the text from that word on, as
 *  written (quotes kept). Unchanged when it has no wrapper, or nothing follows them.
 *  *display*: the chat row's form, which strips only the wall-clock caps (unwrapIndex's
 *  capsOnly) and never a word that runs code (`timeout $(…)`): a row still shows an
 *  assignment, `env -C DIR`, `mutation_check` or any other perl code that ran. */
export function stripWrappers(cmd: string, display = false): string {
  let words = leadingWords(cmd);
  if (display) {
    const at = words.findIndex((w) => w.code);
    if (at >= 0) words = words.slice(0, at);
  }
  const k = unwrapIndex(words.map((w) => w.text), display);
  return k > 0 && k < words.length ? cmd.slice(words[k].start) : cmd;
}

/** Where each top-level command after the first starts (after `; && || | & newline`,
 *  outside quotes and substitutions; nothing after a `<<`). */
function laterStarts(cmd: string): number[] {
  const out: number[] = [];
  let quote = '';
  let depth = 0;
  const n = Math.min(cmd.length, MAX_LINE_CHARS);
  for (let i = 0; i < n; i += 1) {
    const c = cmd[i];
    if (quote) {
      if (c === '\\' && quote === '"') { i += 1; continue; }
      if (c === quote) quote = '';
      continue;
    }
    if (c === '\\') { i += 1; continue; }
    if (c === "'" || c === '"') { quote = c; continue; }
    if (cmd.startsWith('<<', i)) break;
    if (c === '(') { depth += 1; continue; }
    if (c === ')') { depth = Math.max(0, depth - 1); continue; }
    if (depth > 0) continue;
    const two = cmd.startsWith('&&', i) || cmd.startsWith('||', i);
    const amp = c === '&' && cmd[i + 1] !== '>' && !/[<>]/.test(cmd[i - 1] ?? '');
    if (two || c === ';' || c === '|' || c === '\n' || amp) {
      if (two) i += 1;
      let j = i + 1;
      while (j < n && (cmd[j] === ' ' || cmd[j] === '\t')) j += 1;
      out.push(j);
    }
  }
  return out;
}

/** *cmd* with the wrappers opening each LATER command stripped too
 *  (`git add x; perl -e 'alarm 9; exec @ARGV' pytest` → `git add x; pytest`). */
export function stripInnerWrappers(cmd: string, display = false): string {
  let out = cmd;
  for (const at of laterStarts(cmd).reverse()) {
    const rest = out.slice(at);
    const stripped = stripWrappers(rest, display);
    if (stripped !== rest) out = out.slice(0, at) + stripped;
  }
  return out;
}

/** The text of each simple command of *line*, as the backend's `_line_parts` splits it:
 *  at `&& || ; | &` and newlines, at a subshell's `(` / `)` and at a command
 *  substitution (`$(…)`, backticks, `<(…)`: a command of its own, one `$(...)` word in
 *  the command around it), outside quotes; a `#` starting a word comments out the rest
 *  of its line; nothing after the first `<<` is read. */
function lineParts(line: string): string[] {
  const parts: string[] = [];
  let cur: string[] = [];
  const stack: { kind: string; outer: string[]; quote: string }[] = [];
  let quote = '';
  const flush = () => {
    const text = cur.join('').trim();
    if (text) parts.push(text);
    cur = [];
  };
  const last = () => (cur.length ? cur[cur.length - 1].slice(-1) : '');
  const openSubst = (kind: string) => {
    stack.push({ kind, outer: cur, quote });
    cur = [];
    quote = '';
  };
  const closeSubst = () => {
    flush();
    const top = stack.pop()!;
    cur = top.outer;
    quote = top.quote;
    cur.push(SUBST_WORD);
  };
  const n = Math.min(line.length, MAX_LINE_CHARS);
  let i = 0;
  while (i < n) {
    const c = line[i];
    if (quote === "'") {
      cur.push(c);
      if (c === "'") quote = '';
      i += 1;
      continue;
    }
    if (c === '\\' && i + 1 < n) {
      if (line[i + 1] !== '\n') cur.push(line.slice(i, i + 2));
      i += 2;
      continue;
    }
    if (quote === '"' && c === '"') { quote = ''; cur.push(c); i += 1; continue; }
    if (line.startsWith('$(', i)) { openSubst('$'); i += 2; continue; }
    if (c === '`') {
      if (stack.length && stack[stack.length - 1].kind === '`') closeSubst();
      else openSubst('`');
      i += 1;
      continue;
    }
    if (quote === '"') { cur.push(c); i += 1; continue; }
    if (c === "'" || c === '"') {
      quote = c;
      cur.push(c);
    } else if (c === '#' && (!cur.length || WORD_BREAK.includes(last()))) {
      const j = line.indexOf('\n', i);
      i = j < 0 || j >= n ? n : j;
      continue;
    } else if (line.startsWith('<<', i)) {
      break;
    } else if (c === '(') {
      if (cur.length && ['<', '>', '='].includes(last())) openSubst('$');
      else { flush(); stack.push({ kind: '(', outer: [], quote: '' }); }
    } else if (c === ')') {
      const top = stack[stack.length - 1];
      if (top && top.kind === '(') { flush(); stack.pop(); }
      else if (top && top.kind === '$') closeSubst();
      else flush();
    } else if (line.startsWith('&&', i) || line.startsWith('||', i)) {
      flush();
      i += 2;
      continue;
    } else if (';|\n'.includes(c) || (c === '&' && line[i + 1] !== '>' && !(cur.length && '<>'.includes(last())))) {
      flush();
    } else {
      cur.push(c);
    }
    i += 1;
  }
  flush();
  while (stack.length) {
    cur = stack.pop()!.outer;
    flush();
  }
  return parts;
}

/** The words of one command's text as a POSIX shell split passes them on (the
 *  backend's `shlex.split`): whitespace outside quotes separates; quotes are removed;
 *  a backslash escapes the next character (inside double quotes only `"` and `\\`).
 *  An unbalanced quote: the text split at whitespace, as the backend falls back. */
export function shellWords(text: string): string[] {
  const out: string[] = [];
  let word: string | null = null;
  let quote = '';
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quote === "'") {
      if (ch === "'") quote = '';
      else word += ch;
      continue;
    }
    if (quote === '"') {
      if (ch === '\\' && (text[i + 1] === '"' || text[i + 1] === '\\')) { word += text[i + 1]; i += 1; continue; }
      if (ch === '"') quote = '';
      else word += ch;
      continue;
    }
    if (ch === ' ' || ch === '\t' || ch === '\n' || ch === '\r') {
      if (word !== null) out.push(word);
      word = null;
      continue;
    }
    if (word === null) word = '';
    if (ch === '\\' && i + 1 < text.length) { word += text[i + 1]; i += 1; continue; }
    if (ch === "'" || ch === '"') { quote = ch; continue; }
    word += ch;
  }
  if (quote) return text.split(/\s+/).filter(Boolean);
  if (word !== null) out.push(word);
  return out;
}

/** The commands a shell *line* runs, each as its words with the wrappers above removed,
 *  in order (the backend's `commands_in` for the wrappers both sides strip). */
export function commandsIn(line: string): string[][] {
  if (typeof line !== 'string') return [];
  const out: string[][] = [];
  for (const part of lineParts(line)) {
    const words = shellWords(part);
    const inner = words.slice(unwrapIndex(words));
    if (inner.length) out.push(inner);
  }
  return out;
}
