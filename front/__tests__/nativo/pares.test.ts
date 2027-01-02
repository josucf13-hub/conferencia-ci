import { existsSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

// O Metro esgota uma extensão antes de olhar a outra: com `peca.ts` e `peca.native.tsx`, o app instalado leva a da web.
test('cada peça do app instalado tem a mesma extensão da peça da web', () => {
  const src = join(__dirname, '../../src');
  const nativas = (readdirSync(src, { recursive: true }) as string[]).filter((f) => f.includes('.native.'));
  expect(nativas.length).toBeGreaterThan(0);
  expect(nativas.filter((f) => !existsSync(join(src, f.replace('.native.', '.'))))).toEqual([]);
});
