/** @jest-environment node */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { PNG } from 'pngjs';

import { conferirNoAparelho } from '../src/danfe';
import { lerImagem } from '../src/leitor';
import { nitidez, TREMIDA } from '../src/imagem';

// A chave da DANFE fictícia de rota/emissor/test_danfe.py, gerada pelo brazilfiscalreport (leiaute NT 2026.010).
const CHAVE = '35261211222333000181550010000012341876543218';

it('lê a chave no código de barras impresso numa DANFE, em 216 dpi', () => {
  // O recorte das barras da DANFE renderizada a 216 dpi (pypdfium2), em tons de cinza. A 144 dpi o ZXing não lê.
  const png = PNG.sync.read(readFileSync(join(__dirname, 'fixtures/codigo-de-barras-danfe.png')));
  const cinza = Uint8ClampedArray.from({ length: png.width * png.height }, (_, i) => png.data[i * 4]);
  expect(lerImagem(cinza, png.width, png.height)).toEqual({ chave: CHAVE, erro: null });
  expect(lerImagem(new Uint8ClampedArray(png.width * png.height).fill(255), png.width, png.height)).toBeNull();
});

it('lê o código com a borda do quadro ao lado, como na DANFE inteira', () => {
  const png = PNG.sync.read(readFileSync(join(__dirname, 'fixtures/codigo-de-barras-danfe.png')));
  const [borda, largura] = [60, png.width + 60];
  const cinza = new Uint8ClampedArray(largura * png.height).fill(255);
  for (let y = 0; y < png.height; y++) {
    cinza.fill(0, y * largura + 5, y * largura + 8); // o traço do quadro, antes do código
    for (let x = 0; x < png.width; x++) cinza[y * largura + borda + x] = png.data[(y * png.width + x) * 4];
  }
  expect(lerImagem(cinza, largura, png.height)?.chave).toBe(CHAVE);
});

it('mede a foto tremida pela falta de borda', () => {
  const folha = (passo: number) => Uint8ClampedArray.from({ length: 100 * 100 }, (_, i) => 128 + 127 * Math.sin(((i % 100) * Math.PI) / passo));
  expect(nitidez(folha(2), 100, 100)).toBeGreaterThan(TREMIDA); // traços finos e nítidos
  expect(nitidez(folha(25), 100, 100)).toBeLessThan(TREMIDA); // os mesmos traços, espalhados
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
