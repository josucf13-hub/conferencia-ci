import { webcrypto } from 'node:crypto';

import { celular, servidor } from './celular';

// A chave do aparelho no app instalado (#99): a mesma assinatura que o servidor já confere (rota/nucleo/aparelho.py).
beforeEach(() => jest.resetModules()); // cada teste abre o app de novo
function abrir() {
  const modulo = require('../../src/aparelho') as typeof import('../../src/aparelho');
  servidor(() => ({ json: { message: { desafio: 'desafio-1' } } }));
  return modulo;
}
const bytes = (base64: string) => new Uint8Array(Buffer.from(base64, 'base64'));

it('sem chave registrada só lê', async () => {
  const { assinatura, chavePublica } = abrir();
  expect(await chavePublica()).toBeUndefined();
  expect(await assinatura('Emitir', 'NOTA-1')).toEqual({});
});

it('assina o desafio, a ação e a Nota no formato do WebCrypto', async () => {
  const { assinatura, chavePublica } = abrir();
  const publica = (await chavePublica(true))!;
  const [desafio, assinada] = (await assinatura('Emitir', 'NOTA-1'))['X-Rota-Aparelho'].split('.');

  expect(desafio).toBe('desafio-1');
  expect(bytes(assinada)).toHaveLength(64); // r e s, como o servidor confere
  const chave = await webcrypto.subtle.importKey('spki', bytes(publica), { name: 'ECDSA', namedCurve: 'P-256' }, false, ['verify']);
  const confere = (texto: string) =>
    webcrypto.subtle.verify({ name: 'ECDSA', hash: 'SHA-256' }, chave, bytes(assinada), new TextEncoder().encode(texto));
  expect(await confere('desafio-1\nEmitir\nNOTA-1')).toBe(true);
  expect(await confere('desafio-1\nCancelar\nNOTA-1')).toBe(false);
});

it('a chave é a mesma depois de fechar o app, e só o cofre do sistema a guarda', async () => {
  const antes = await abrir().chavePublica(true);
  jest.resetModules();
  expect(await abrir().chavePublica(true)).toBe(antes);
  expect([...celular.cofre.keys()]).toEqual(['aparelho']);
  expect(celular.arquivos.size).toBe(0);
});
