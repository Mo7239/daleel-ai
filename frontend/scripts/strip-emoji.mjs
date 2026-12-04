// Removes every emoji from text files — a project rule: no emoji anywhere on the site.
//
//   node scripts/strip-emoji.mjs                    fix everything under src/
//   node scripts/strip-emoji.mjs ../backend         fix another folder (or one file)
//   node scripts/strip-emoji.mjs --check src        only report; exit code 1 if any is found (npm run check uses it)
//
// An emoji = any Unicode "Extended_Pictographic" character (waving hand, check mark, cross, warning sign, star …)
// with whatever is glued to it (skin tones, the emoji-style selector FE0F, the zero-width joiners of family/job
// emoji), keycaps and flags. (This file itself holds no emoji, so running the script on it changes nothing.)
// Kept on purpose: © ® ™ ‼ and plain arrows (↔ ↕ ↩ …): text symbols. Arabic, — … · → and the rest are untouched.
// The spaces an emoji leaves behind are tidied; indentation never changes.
import { readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { extname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const KEEP = new Set(['©', '®', '™', '‼', '⁉', '↔', '↕', '↖', '↗', '↘', '↙', '↩', '↪'])
const SKIP_DIRS = new Set(['node_modules', '.git', 'dist', 'build', 'coverage', '.venv', 'venv', 'myenv',
  '__pycache__', '.mypy_cache', '.ruff_cache', '.pytest_cache', '.vite'])
const TEXT_EXT = new Set(['.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.json', '.css', '.html', '.md', '.py',
  '.toml', '.txt', '.yml', '.yaml', '.sql', '.ini', '.cfg', '.example', '.svg'])

const PICTO = String.raw`\p{Extended_Pictographic}`
const GLUE = String.raw`(?:\p{Emoji_Modifier}|\uFE0F|\u20E3)*`
const EMOJI = new RegExp(
  String.raw`\p{Regional_Indicator}{2}|[0-9#*]\uFE0F?\u20E3|${PICTO}${GLUE}(?:\u200D${PICTO}${GLUE})*`,
  'gu',
)
const HOLE = '\uE000' // marks where an emoji was until the spaces are tidied (a private-use char: never in real text)

/** Input: a file's text. Output: the text without emoji, and how many were removed. */
export function stripEmoji(text) {
  let removed = 0
  const marked = text.replace(EMOJI, (emoji) => {
    if (KEEP.has(emoji)) return emoji
    removed++
    return HOLE
  })
  if (removed === 0) return { text, removed }
  return { text: marked.split('\n').map(tidy).join('\n'), removed }
}

/** With E = an emoji: "أهلًا يا سارة E" → "أهلًا يا سارة" · "E تم" → "تم" · "a E b" → "a b" · "    E غلط" keeps
 *  its indentation · "print('E تم')" → "print('تم')" · "تمE" → "تم". */
function tidy(line) {
  if (!line.includes(HOLE)) return line
  const indent = /^[ \t]*/.exec(line)[0]
  const body = line
    .slice(indent.length)
    .replace(/(['"`([{>«])\uE000+[ \t]*/g, '$1') // right after an opening quote / bracket / tag
    .replace(/(^|[ \t]+)\uE000+[ \t]*/g, (run, spaceBefore, offset, whole) => {
      const next = whole.charAt(offset + run.length)
      if (offset === 0 && spaceBefore === '') return '' // at the start: drop it and the space after it
      if (next === '' || /['"`)\]}<.,،:;!?؟]/.test(next)) return '' // at the end, or before closing punctuation / a tag
      return ' ' // between two words: exactly one space
    })
    .replaceAll(HOLE, '') // glued to a word
  return indent + body
}

function* textFiles(path) {
  if (statSync(path).isFile()) {
    yield path
    return
  }
  for (const entry of readdirSync(path, { withFileTypes: true })) {
    const full = join(path, entry.name)
    if (entry.isDirectory()) {
      if (!SKIP_DIRS.has(entry.name)) yield* textFiles(full)
    } else if (TEXT_EXT.has(extname(entry.name))) {
      yield full
    }
  }
}

function main(args) {
  const check = args.includes('--check')
  const targets = args.filter((a) => a !== '--check')
  let total = 0
  let files = 0
  for (const target of targets.length > 0 ? targets : ['src']) {
    for (const file of textFiles(target)) {
      const original = readFileSync(file, 'utf8')
      if (original.includes('\u0000')) continue // a NUL byte: not really a text file
      const { text, removed } = stripEmoji(original)
      if (removed === 0) continue
      total += removed
      files++
      console.log(`${check ? 'found' : 'fixed'}  ${relative(process.cwd(), file)}  (${removed})`)
      if (!check) writeFileSync(file, text, 'utf8')
    }
  }
  if (total === 0) {
    console.log('No emoji found.')
    return
  }
  console.log(`${check ? 'Found' : 'Removed'} ${total} emoji in ${files} file(s).`)
  if (check) {
    console.log('Fix them with: npm run emoji:fix')
    process.exitCode = 1
  }
}

// run only when called from the terminal (the tests import stripEmoji without running main)
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2))
}