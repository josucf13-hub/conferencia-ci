/** @jest-environment node */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { PNG } from 'pngjs';

import { conferirNoAparelho } from '../src/danfe';
import { lerImagem } from '../src/leitor';

// A chave da DANFE fictícia de rota/emissor/test_danfe.py, gerada pelo brazilfiscalreport (leiaute NT 2026.010).
const CHAVE = '35261211222333000181550010000012341876543218';

it('lê a chave no código de barras impresso numa DANFE, em 216 dpi', () => {
  // O recorte das barras da DANFE renderizada a 216 dpi (pypdfium2), em tons de cinza. A 144 dpi o ZXing não lê.
  const png = PNG.sync.read(readFileSync(join(__dirname, 'fixtures/codigo-de-barras-danfe.png')));
  const cinza = Uint8ClampedArray.from({ length: png.width * png.height }, (_, i) => png.data[i * 4]);
  expect(lerImagem(cinza, png.width, png.height)).toEqual({ chave: CHAVE, erro: null });
  expect(lerImagem(new Uint8ClampedArray(png.width * png.height).fill(255), png.width, png.height)).toBeNull();
});

it('avisa dígito errado, chave curta e chave que não é de NF-e', () => {
  expect(conferirNoAparelho(CHAVE.slice(0, 43) + '9').erro).toMatch(/último número/);
  expect(conferirNoAparelho(CHAVE.slice(0, 40)).erro).toMatch(/44 posições/);
  const cte = '35261211222333000181570010000000011000000013';
  expect(conferirNoAparelho(cte).erro).toMatch(/não é de uma NF-e/);
});

it('aceita a chave digitada em blocos de 4 e o CNPJ alfanumérico', () => {
  expect(conferirNoAparelho(CHAVE.match(/.{4}/g)!.join(' '))).toEqual({ chave: CHAVE, erro: null });
  // Chave com CNPJ 12ABC34501DE35, dígito calculado pelo rota/emissor/dfe.py (test_danfe.py usa a mesma).
  expect(conferirNoAparelho('35261212abc34501de35550010000012341876543219').erro).toBeNull();
});
