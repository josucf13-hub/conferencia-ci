/** @jest-environment node */
import { assinatura, chavePublica } from '../src/aparelho';

// O servidor só entrega o desafio; quem confere a assinatura é rota/nucleo/aparelho.py (test_aparelho.py).
globalThis.fetch = jest.fn(async () => ({ json: async () => ({ message: { desafio: 'desafio-1' } }) })) as unknown as typeof fetch;

// O structuredClone do Jest (serialize do v8) perde o CryptoKey, que o do navegador clona. Aqui o par guardado
// no IndexedDB falso fica com as mesmas chaves, como no navegador.
const clonar = globalThis.structuredClone;
globalThis.structuredClone = ((v: unknown) => (v && typeof v === 'object' && 'privateKey' in v ? { ...v } : clonar(v))) as typeof structuredClone;

const bytes = (b64: string) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));

it('sem par guardado não assina e não inventa chave', async () => {
  expect(await chavePublica()).toBeUndefined();
  expect(await assinatura('Emitir', 'NOTA-1')).toEqual({});
});

it('gera um par só uma vez, com a privada não exportável, e assina desafio, ação e Nota', async () => {
  const publica = await chavePublica(true);
  expect(await chavePublica(true)).toBe(publica);

  const { 'X-Rota-Aparelho': cabecalho } = await assinatura('Emitir', 'NOTA-1');
  const [desafio, assinada] = cabecalho.split('.');
  expect(desafio).toBe('desafio-1');
  expect(bytes(assinada)).toHaveLength(64); // r e s, como o servidor espera

  const chave = await crypto.subtle.importKey('spki', bytes(publica!), { name: 'ECDSA', namedCurve: 'P-256' }, true, ['verify']);
  const conferir = (texto: string) =>
    crypto.subtle.verify({ name: 'ECDSA', hash: 'SHA-256' }, chave, bytes(assinada), new TextEncoder().encode(texto));
  expect(await conferir('desafio-1\nEmitir\nNOTA-1')).toBe(true);
  expect(await conferir('desafio-1\nCancelar\nNOTA-1')).toBe(false);

  const guardado = await new Promise<CryptoKeyPair>((ok) => {
    const abrir = indexedDB.open('rota-aparelho', 1);
    abrir.onsuccess = () => {
      const req = abrir.result.transaction('chaves').objectStore('chaves').get('par');
      req.onsuccess = () => ok(req.result);
    };
  });
  expect(guardado.privateKey.extractable).toBe(false);
  await expect(crypto.subtle.exportKey('pkcs8', guardado.privateKey)).rejects.toThrow();
});
