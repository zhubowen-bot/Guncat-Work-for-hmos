// Port production pure-logic ArkTS-compatible .ts modules into Node-loadable .ts with explicit extensions.
// No production file is modified. Used only by validation tests.
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
const here = dirname(fileURLToPath(import.meta.url));
const srcDir = join(here, '..', '..', 'entry', 'src', 'main', 'ets', 'context');
const outDir = join(here, 'gen-prod');
mkdirSync(outDir, { recursive: true });
for (const name of readdirSync(srcDir)) {
  if (!name.endsWith('.ts')) continue;
  let text = readFileSync(join(srcDir, name), 'utf8');
  text = text.replace(/(from\s+['"])(\.[^'"]*)(['"])/g, (m, a, spec, b) => a + (spec.endsWith('.ts') ? spec : spec + '.ts') + b);
  writeFileSync(join(outDir, name), text);
  console.log('ported production', name);
}
